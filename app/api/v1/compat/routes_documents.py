"""兼容层：文档上传 / 删除 / 单篇重建。

原项目前端有两种上传方式：
    .md / .txt  → JSON {kb_id, title, content}
    .pdf / .docx → multipart（file 字段）
我们后端只吃文本，二进制格式会明确返回“不支持”，而不是假装成功。
"""

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_tenant
from app.api.v1.compat.response import (
    CODE_NOT_FOUND,
    CODE_NOT_IMPLEMENTED,
    CODE_PARAM_ERROR,
    fail,
    ok,
)
from app.api.v1.compat.serialize import document_item, parse_uuid
from app.db.session import get_db
from app.models.tenant import Tenant
from app.providers.keyword_search import elasticsearch as keyword_search
from app.repositories.document_repository import DocumentRepository
from app.services.document_service import DocumentService
from app.schemas.document import DocumentCreate
from app.tasks.indexing import index_document_task
from app.utils.document_parser import docx_to_text, pdf_to_text

router = APIRouter(prefix="/api/v1/documents", tags=["compat"])


def _accepted(doc) -> dict:
    return {
        "document_id": str(doc.document_id),
        "kb_id": str(doc.kb_id),
        "status": doc.status,
        "chunk_count": doc.chunk_count,
    }


@router.post("/upload")
async def upload_document(
    request: Request,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    content_type = request.headers.get("content-type", "")
    kb_id_raw: str | None
    title: str | None
    content: str | None

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        kb_id_raw = str(form.get("kb_id") or "")
        title = str(form.get("title") or "")
        uploaded = form.get("file")
        filename = str(getattr(uploaded, "filename", "") or title).lower()
        raw_bytes = await uploaded.read() if uploaded is not None else b""

        if filename.endswith(".pdf"):
            content = pdf_to_text(raw_bytes)
        elif filename.endswith(".docx"):
            content = docx_to_text(raw_bytes)
        elif filename.endswith((".doc", ".xls", ".xlsx", ".ppt", ".pptx")):
            # .doc/.xls/.ppt 是老的二进制格式，没有靠谱的纯 Python 解析
            return fail(
                CODE_NOT_IMPLEMENTED,
                "暂不支持该格式，请另存为 .docx / .pdf 或直接上传 .md / .txt",
            )
        else:
            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                return fail(
                    CODE_NOT_IMPLEMENTED,
                    "文件不是 UTF-8 文本，请转成 .md / .txt 或上传 .docx / .pdf",
                )

        if not content:
            return fail(
                CODE_NOT_IMPLEMENTED,
                "文件解析后没有文字内容（可能是扫描件或加密文件），请先转成文本",
            )
    else:
        payload = await request.json()
        kb_id_raw = str(payload.get("kb_id") or "")
        title = payload.get("title")
        content = payload.get("content")

    kb_id = parse_uuid(kb_id_raw)
    if kb_id is None:
        return fail(CODE_PARAM_ERROR, "kb_id 不合法")
    if not title or not content:
        return fail(CODE_PARAM_ERROR, "title 和 content 不能为空")

    service = DocumentService(db)
    try:
        doc = await service.create_pending(
            tenant,
            kb_id,
            DocumentCreate(title=str(title)[:512], content=str(content)),
        )
    except Exception as exc:  # noqa: BLE001 - 配额/知识库不存在都从这里冒出来
        detail = getattr(exc, "detail", None) or str(exc)
        return fail(CODE_PARAM_ERROR, str(detail))

    try:
        index_document_task.delay(str(doc.document_id))
    except Exception as exc:  # noqa: BLE001
        await DocumentRepository(db).mark_failed(doc.document_id, f"入队失败：{exc}")
        return fail(CODE_NOT_IMPLEMENTED, "索引队列不可用（worker 未启动）")

    return ok(_accepted(doc))


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    parsed = parse_uuid(document_id)
    if parsed is None:
        return fail(CODE_PARAM_ERROR, "document_id 不合法")

    repo = DocumentRepository(db)
    doc = await repo.get(tenant.tenant_id, parsed)
    if doc is None:
        return fail(CODE_NOT_FOUND, "文档不存在")

    try:
        await keyword_search.delete_document_chunks(doc.document_id)
    except Exception:  # noqa: BLE001 - ES 失败不阻塞删文档
        pass
    await repo.delete(tenant.tenant_id, parsed)
    return ok(None)


@router.post("/{document_id}/reindex")
async def reindex_document(
    document_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    parsed = parse_uuid(document_id)
    if parsed is None:
        return fail(CODE_PARAM_ERROR, "document_id 不合法")

    repo = DocumentRepository(db)
    doc = await repo.get(tenant.tenant_id, parsed)
    if doc is None:
        return fail(CODE_NOT_FOUND, "文档不存在")

    # 并发索引数受套餐限制，重建也要过这一关
    from app.services.quota_service import QuotaService
    from fastapi import HTTPException

    try:
        await QuotaService(db).check_reindex(tenant)
    except HTTPException as exc:
        return fail(20014, str(exc.detail))

    await repo.reset_for_reindex(doc.document_id)
    try:
        index_document_task.delay(str(doc.document_id))
    except Exception as exc:  # noqa: BLE001
        await repo.mark_failed(doc.document_id, f"入队失败：{exc}")
        return fail(CODE_NOT_IMPLEMENTED, "索引队列不可用（worker 未启动）")

    refreshed = await repo.get(tenant.tenant_id, parsed)
    return ok(document_item(refreshed or doc))


__all__ = ["router", "uuid"]
