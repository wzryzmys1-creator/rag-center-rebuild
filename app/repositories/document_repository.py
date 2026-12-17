import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chunk import Chunk
from app.models.document import Document


class DocumentRepository:
    """documents / chunks 两张表的 SQL 都在这里，全部带 tenant_id 过滤。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self, tenant_id: str, kb_id: uuid.UUID, title: str, raw_content: str = ""
    ) -> Document:
        """先落一行 status=0，后面任何一步失败都还有记录可查。"""
        doc = Document(
            tenant_id=tenant_id,
            kb_id=kb_id,
            title=title,
            raw_content=raw_content,
            status=0,
        )
        self.db.add(doc)
        await self.db.commit()
        await self.db.refresh(doc)
        return doc

    async def get_by_document_id(self, document_id: uuid.UUID) -> Document | None:
        """worker 用：任务里只有 document_id，没有租户上下文。"""
        return await self.db.get(Document, document_id)

    async def get(self, tenant_id: str, document_id: uuid.UUID) -> Document | None:
        result = await self.db.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.document_id == document_id,
            )
        )
        return result.scalar_one_or_none()

    async def replace_chunks(self, document_id: uuid.UUID, chunks: list[Chunk]) -> None:
        """先删旧的再写新的：重试同一个文档时不会留下重复块。"""
        await self.db.execute(delete(Chunk).where(Chunk.document_id == document_id))
        self.db.add_all(chunks)
        await self.db.commit()

    async def mark_ready(self, document_id: uuid.UUID, chunk_count: int) -> None:
        await self.db.execute(
            update(Document)
            .where(Document.document_id == document_id)
            .values(status=1, chunk_count=chunk_count, error_message=None)
        )
        await self.db.commit()

    async def mark_failed(self, document_id: uuid.UUID, message: str) -> None:
        # 先回滚：上一段事务可能已经被 PG 标记为中止
        await self.db.rollback()
        await self.db.execute(
            update(Document)
            .where(Document.document_id == document_id)
            .values(status=2, error_message=message[:2000])
        )
        await self.db.commit()

    async def count_by_kb_id(self, tenant_id: str, kb_id: uuid.UUID) -> int:
        """这个知识库里已有几篇文档（套餐配额用）。"""
        result = await self.db.execute(
            select(func.count())
            .select_from(Document)
            .where(Document.tenant_id == tenant_id, Document.kb_id == kb_id)
        )
        return int(result.scalar_one())

    async def count_processing_by_tenant(self, tenant_id: str) -> int:
        """这个租户当前有几篇文档处于处理中（status=0）。"""
        result = await self.db.execute(
            select(func.count())
            .select_from(Document)
            .where(Document.tenant_id == tenant_id, Document.status == 0)
        )
        return int(result.scalar_one())

    async def list_by_kb(self, tenant_id: str, kb_id: uuid.UUID) -> list[Document]:
        """重建索引用：把这个库里的文档全部捞出来重新排队。"""
        result = await self.db.execute(
            select(Document)
            .where(Document.tenant_id == tenant_id, Document.kb_id == kb_id)
            .order_by(Document.created_at)
        )
        return list(result.scalars())

    async def list_by_tenant(self, tenant_id: str) -> list[Document]:
        """兼容层用：一次取出该租户所有文档，按库分组交给调用方。"""
        result = await self.db.execute(
            select(Document)
            .where(Document.tenant_id == tenant_id)
            .order_by(Document.created_at)
        )
        return list(result.scalars())

    async def delete(self, tenant_id: str, document_id: uuid.UUID) -> bool:
        """删文档：chunks 由外键 CASCADE 带走，ES 由调用方先清。"""
        result = await self.db.execute(
            delete(Document).where(
                Document.tenant_id == tenant_id,
                Document.document_id == document_id,
            )
        )
        await self.db.commit()
        return (result.rowcount or 0) > 0

    async def reset_for_reindex(self, document_id: uuid.UUID) -> None:
        """重建索引前把状态拨回处理中，清掉上次的块数和错误信息。"""
        await self.db.execute(
            update(Document)
            .where(Document.document_id == document_id)
            .values(status=0, chunk_count=0, error_message=None)
        )
        await self.db.commit()
