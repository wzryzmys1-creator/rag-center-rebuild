from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_base import KnowledgeBase
from app.models.tenant import Tenant
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.schemas.knowledge_base import KnowledgeBaseCreate
from app.services.quota_service import QuotaService


class KnowledgeBaseService:
    """业务层：租户从入口传进来，这里只管业务规则（套餐配额以后加在这里）。"""

    def __init__(self, db: AsyncSession) -> None:
        self.repo = KnowledgeBaseRepository(db)
        self.quota = QuotaService(db)

    async def create(self, tenant: Tenant, payload: KnowledgeBaseCreate) -> KnowledgeBase:
        # 先问配额：建库数超过套餐上限直接拒绝，不进仓储层
        await self.quota.check_create_kb(tenant)
        return await self.repo.create(
            tenant_id=tenant.tenant_id,
            name=payload.name,
            description=payload.description,
        )

    async def list(self, tenant: Tenant) -> list[KnowledgeBase]:
        return await self.repo.list_by_tenant(tenant.tenant_id)
