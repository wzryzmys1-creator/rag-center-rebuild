"""兼容层：知识库的增删改查 + 文件树。

路径与响应格式都照原项目前端：/knowledge-bases/create、/tree、/{id}。
错误一律 HTTP 200 + code != 0，前端靠 code 判断。
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_tenant
from app.api.v1.compat.response import (
    CODE_NOT_FOUND,
    CODE_PARAM_ERROR,
    fail,
    ok,
)
from app.api.v1.compat.serialize import (
    kb_brief,
    kb_detail,
    parse_uuid,
    tenant_tree,
)
from app.db.session import get_db
from app.models.document import Document
from app.models.tenant import Tenant
from app.providers.keyword_search import elasticsearch as keyword_search
from app.repositories.document_repository import DocumentRepository
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.services.knowledge_base_service import KnowledgeBaseService
from app.services.quota_service import QuotaService

router = APIRouter(prefix="/api/v1/knowledge-bases", tags=["compat"])


def _group_documents(docs: list[Document]) -> dict[uuid.UUID, list[Document]]:
    grouped: dict[uuid.UUID, list[Document]] = {}
    for doc in docs:
        grouped.setdefault(doc.kb_id, []).append(doc)
    return grouped


@router.post("/create")
async def create_knowledge_base(
    payload: dict,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return fail(CODE_PARAM_ERROR, "知识库名称不能为空")

    from app.schemas.knowledge_base import KnowledgeBaseCreate

    try:
        kb = await KnowledgeBaseService(db).create(
            tenant,
            KnowledgeBaseCreate(name=name, description=payload.get("description") or ""),
        )
    except HTTPException as exc:
        return fail(20014, str(exc.detail))
    return ok(kb_brief(kb))


@router.get("/tree")
async def knowledge_base_tree(
    keyword: str | None = None,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    kbs = await KnowledgeBaseRepository(db).list_by_tenant(tenant.tenant_id)
    if keyword:
        needle = keyword.strip().lower()
        kbs = [kb for kb in kbs if needle in kb.name.lower()]

    docs = await DocumentRepository(db).list_by_tenant(tenant.tenant_id)
    grouped = _group_documents(docs)
    items = [(kb, grouped.get(kb.kb_id, [])) for kb in kbs]
    return ok(tenant_tree(tenant, items))


@router.get("/{kb_id}")
async def knowledge_base_detail(
    kb_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    parsed = parse_uuid(kb_id)
    if parsed is None:
        return fail(CODE_PARAM_ERROR, "kb_id 不合法")

    kb = await KnowledgeBaseRepository(db).get(tenant.tenant_id, parsed)
    if kb is None:
        return fail(CODE_NOT_FOUND, "知识库不存在")
    docs = await DocumentRepository(db).list_by_kb(tenant.tenant_id, parsed)
    return ok(kb_detail(kb, docs))


@router.patch("/{kb_id}")
async def update_knowledge_base(
    kb_id: str,
    payload: dict,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    parsed = parse_uuid(kb_id)
    if parsed is None:
        return fail(CODE_PARAM_ERROR, "kb_id 不合法")

    repo = KnowledgeBaseRepository(db)
    kb = await repo.update(
        tenant.tenant_id,
        parsed,
        name=payload.get("name"),
        description=payload.get("description"),
    )
    if kb is None:
        return fail(CODE_NOT_FOUND, "知识库不存在")
    docs = await DocumentRepository(db).list_by_kb(tenant.tenant_id, parsed)
    return ok(kb_detail(kb, docs))


@router.delete("/{kb_id}")
async def delete_knowledge_base(
    kb_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    parsed = parse_uuid(kb_id)
    if parsed is None:
        return fail(CODE_PARAM_ERROR, "kb_id 不合法")

    kb_repo = KnowledgeBaseRepository(db)
    kb = await kb_repo.get(tenant.tenant_id, parsed)
    if kb is None:
        return fail(CODE_NOT_FOUND, "知识库不存在")

    # 先清 ES：PG 侧靠外键 CASCADE 一起删，ES 没有外键
    docs = await DocumentRepository(db).list_by_kb(tenant.tenant_id, parsed)
    for doc in docs:
        try:
            await keyword_search.delete_document_chunks(doc.document_id)
        except Exception:  # noqa: BLE001 - ES 挂了不阻塞删库
            pass

    await kb_repo.delete(tenant.tenant_id, parsed)
    return ok(None)


# 供配额检查复用，避免循环导入时的重复实现
__all__ = ["router", "QuotaService"]
