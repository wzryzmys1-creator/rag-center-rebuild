import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_base import KnowledgeBase


class KnowledgeBaseRepository:
    """所有 SQL 都带上 tenant_id，这一层不给调用方"忘记过滤"的机会。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, tenant_id: str, name: str, description: str) -> KnowledgeBase:
        kb = KnowledgeBase(tenant_id=tenant_id, name=name, description=description)
        self.db.add(kb)
        await self.db.commit()
        await self.db.refresh(kb)
        return kb

    async def list_by_tenant(self, tenant_id: str) -> list[KnowledgeBase]:
        result = await self.db.execute(
            select(KnowledgeBase)
            .where(KnowledgeBase.tenant_id == tenant_id)
            .order_by(KnowledgeBase.created_at.desc())
        )
        return list(result.scalars())

    async def get(self, tenant_id: str, kb_id: uuid.UUID) -> KnowledgeBase | None:
        """同时按 tenant_id 和 kb_id 查：拿到别人的 kb_id 也查不出东西。"""
        result = await self.db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.kb_id == kb_id,
            )
        )
        return result.scalar_one_or_none()

    async def count_by_tenant(self, tenant_id: str) -> int:
        """这个租户已经有几个知识库（套餐配额用）。"""
        result = await self.db.execute(
            select(func.count())
            .select_from(KnowledgeBase)
            .where(KnowledgeBase.tenant_id == tenant_id)
        )
        return int(result.scalar_one())

    async def update(
        self,
        tenant_id: str,
        kb_id: uuid.UUID,
        name: str | None,
        description: str | None,
    ) -> KnowledgeBase | None:
        """兼容层用：只允许改名字和描述，其它字段不让动。"""
        kb = await self.get(tenant_id, kb_id)
        if kb is None:
            return None
        if name is not None:
            kb.name = name
        if description is not None:
            kb.description = description
        await self.db.commit()
        await self.db.refresh(kb)
        return kb

    async def delete(self, tenant_id: str, kb_id: uuid.UUID) -> bool:
        """删库：documents/chunks 由外键 CASCADE 带走，ES 由调用方先清。"""
        from sqlalchemy import delete as sa_delete

        result = await self.db.execute(
            sa_delete(KnowledgeBase).where(
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.kb_id == kb_id,
            )
        )
        await self.db.commit()
        return (result.rowcount or 0) > 0
