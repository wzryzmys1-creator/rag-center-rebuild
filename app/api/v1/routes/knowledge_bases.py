from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_tenant
from app.db.session import get_db
from app.models.tenant import Tenant
from app.schemas.knowledge_base import KnowledgeBaseCreate, KnowledgeBaseRead
from app.services.knowledge_base_service import KnowledgeBaseService

router = APIRouter(prefix="/api/v1/knowledge-bases", tags=["knowledge-bases"])


@router.post("", response_model=KnowledgeBaseRead, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    payload: KnowledgeBaseCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeBaseRead:
    service = KnowledgeBaseService(db)
    kb = await service.create(tenant, payload)
    return KnowledgeBaseRead.model_validate(kb)


@router.get("", response_model=list[KnowledgeBaseRead])
async def list_knowledge_bases(
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeBaseRead]:
    service = KnowledgeBaseService(db)
    items = await service.list(tenant)
    return [KnowledgeBaseRead.model_validate(item) for item in items]
