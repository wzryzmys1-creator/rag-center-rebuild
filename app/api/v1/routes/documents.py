import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_tenant
from app.db.session import get_db
from app.models.tenant import Tenant
from app.repositories.document_repository import DocumentRepository
from app.schemas.document import DocumentCreate, DocumentRead
from app.services.document_service import DocumentService
from app.tasks.indexing import index_document_task

router = APIRouter(
    prefix="/api/v1/knowledge-bases/{kb_id}/documents", tags=["documents"]
)
reindex_router = APIRouter(prefix="/api/v1/knowledge-bases", tags=["documents"])


@router.post("", response_model=DocumentRead, status_code=status.HTTP_202_ACCEPTED)
async def create_document(
    kb_id: uuid.UUID,
    payload: DocumentCreate,
    response: Response,
    wait: bool = False,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> DocumentRead:
    """默认异步：落一行 status=0 → 丢进队列 → 立刻返回 202，客户端靠 GET 轮询。

    wait=true 时同步等索引跑完（脚本、评测用），返回 201。
    """
    service = DocumentService(db)

    if wait:
        doc = await service.ingest(tenant, kb_id, payload)
        response.status_code = status.HTTP_201_CREATED
        return DocumentRead.model_validate(doc)

    doc = await service.create_pending(tenant, kb_id, payload)
    try:
        index_document_task.delay(str(doc.document_id))
    except Exception as exc:  # noqa: BLE001 - 队列不可用要让调用方知道
        await DocumentRepository(db).mark_failed(
            doc.document_id, f"任务入队失败：{exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="索引队列不可用（worker/broker 未就绪），请稍后重试",
        ) from exc
    return DocumentRead.model_validate(doc)


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(
    kb_id: uuid.UUID,
    document_id: uuid.UUID,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> DocumentRead:
    """轮询用：0=处理中，1=完成，2=失败（失败原因在 error_message）。"""
    doc = await DocumentRepository(db).get(tenant.tenant_id, document_id)
    if doc is None or doc.kb_id != kb_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
    return DocumentRead.model_validate(doc)


@reindex_router.post(
    "/{kb_id}/reindex", status_code=status.HTTP_202_ACCEPTED
)
async def reindex_knowledge_base(
    kb_id: uuid.UUID,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """清库重建：把库里所有文档状态拨回 0，逐篇重新入队。"""
    service = DocumentService(db)
    docs = await service.prepare_reindex(tenant, kb_id)

    queued = 0
    for doc in docs:
        try:
            index_document_task.delay(str(doc.document_id))
            queued += 1
        except Exception as exc:  # noqa: BLE001
            await DocumentRepository(db).mark_failed(
                doc.document_id, f"重建入队失败：{exc}"
            )
    return {"kb_id": str(kb_id), "queued": queued, "total": len(docs)}
