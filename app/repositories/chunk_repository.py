import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chunk import Chunk


class ChunkRepository:
    """chunks 的读取侧：向量召回 + 相邻块。所有查询都带 tenant_id。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def search_similar(
        self,
        tenant_id: str,
        kb_ids: list[uuid.UUID],
        query_vector: list[float],
        top_k: int,
    ) -> list[tuple[Chunk, float]]:
        distance = Chunk.embedding.cosine_distance(query_vector)
        stmt = (
            select(Chunk, distance.label("distance"))
            # 先按租户 + 知识库收敛范围，再让 HNSW 在这个范围内排序
            .where(Chunk.tenant_id == tenant_id, Chunk.kb_id.in_(kb_ids))
            # <=> 是距离，越小越像，所以默认 ASC
            .order_by(distance)
            .limit(top_k)
        )
        rows = await self.db.execute(stmt)
        return [(row[0], row[1]) for row in rows]

    async def list_by_ids(
        self, tenant_id: str, chunk_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, Chunk]:
        """关键词召回只拿到 chunk_id，内容回 PG 取（ES 里不存正文的来源真相）。"""
        result = await self.db.execute(
            select(Chunk).where(
                Chunk.tenant_id == tenant_id, Chunk.chunk_id.in_(chunk_ids)
            )
        )
        return {chunk.chunk_id: chunk for chunk in result.scalars()}

    async def list_neighbors(
        self, tenant_id: str, document_id: uuid.UUID, indexes: list[int]
    ) -> list[Chunk]:
        """相邻块靠 document_id + chunk_index 直接取，不需要 prev/next 字段。"""
        if not indexes:
            return []
        result = await self.db.execute(
            select(Chunk).where(
                Chunk.tenant_id == tenant_id,
                Chunk.document_id == document_id,
                Chunk.chunk_index.in_(indexes),
            )
        )
        return list(result.scalars())
