"""静态配额：数一数已有的东西，超过套餐上限就拒绝。

和限流（Redis 计数）的区别：
    这里数的是"库里真有几行"，慢一点没关系（建库、入库本来就是低频动作）；
    限流数的是"这一秒来了几次"，必须用 Redis，下一块再写。
"""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import Tenant
from app.repositories.document_repository import DocumentRepository
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.tenant.plan_resolver import PlanContext, PlanResolver


class QuotaService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.kb_repo = KnowledgeBaseRepository(db)
        self.doc_repo = DocumentRepository(db)

    def resolve_plan(self, tenant: Tenant) -> PlanContext:
        return PlanResolver.resolve_plan(tenant)

    async def check_create_kb(self, tenant: Tenant) -> None:
        """建知识库之前拦一道：free 只能有 1 个，pro 能到 50 个。"""
        plan = self.resolve_plan(tenant)
        count = await self.kb_repo.count_by_tenant(tenant.tenant_id)
        # max_kb 的含义是"最多允许有几个"，所以已经有了 max_kb 个就要拒绝
        if count >= plan.limits.max_kb:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"{plan.plan} 套餐最多 {plan.limits.max_kb} 个知识库，"
                    f"当前已有 {count} 个"
                ),
            )

    async def check_upload_document(self, tenant: Tenant, kb_id: uuid.UUID) -> None:
        """入库之前拦两道：这个库放满了没、同时处理的文档太多了没。"""
        plan = self.resolve_plan(tenant)

        doc_count = await self.doc_repo.count_by_kb_id(tenant.tenant_id, kb_id)
        if doc_count >= plan.limits.max_documents_per_kb:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"单库文档数已达上限（{plan.limits.max_documents_per_kb}），"
                    f"当前 {doc_count} 篇"
                ),
            )

        await self.check_reindex(tenant)

    async def check_reindex(self, tenant: Tenant) -> None:
        """重建索引/入库共用的检查：同时处理中的文档数不能超上限。"""
        plan = self.resolve_plan(tenant)
        processing = await self.doc_repo.count_processing_by_tenant(tenant.tenant_id)
        if processing >= plan.limits.max_processing_documents:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"同时处理的文档数已达上限"
                    f"（{plan.limits.max_processing_documents}），"
                    f"当前 {processing} 篇在处理中"
                ),
            )
