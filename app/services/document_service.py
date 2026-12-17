import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.tenant import Tenant
from app.providers.embedding.dashscope import embed_texts
from app.providers.keyword_search import elasticsearch as keyword_search
from app.repositories.document_repository import DocumentRepository
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.schemas.document import DocumentCreate
from app.services.quota_service import QuotaService
from app.utils.markdown_chunker import ChunkPiece, chunk_markdown

logger = logging.getLogger(__name__)


class DocumentService:
    """入库编排：建文档行 → 切块 → 向量化 → 写 chunks → 收尾改状态。

    两个入口共用同一段索引逻辑：
        ingest()          同步：建行 + 立刻索引（脚本、评测用）
        index_document()  异步：Celery worker 只拿 document_id，自己从库里读原文
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = DocumentRepository(db)
        self.kb_repo = KnowledgeBaseRepository(db)
        self.quota = QuotaService(db)

    async def create_pending(
        self, tenant: Tenant, kb_id: uuid.UUID, payload: DocumentCreate
    ) -> Document:
        """校验 + 落一行 status=0，不干重活。异步模式用它。"""
        kb = await self.kb_repo.get(tenant.tenant_id, kb_id)
        if kb is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")

        # 入库前查配额：单库文档数上限、同时处理中的文档数上限
        await self.quota.check_upload_document(tenant, kb_id)
        return await self.repo.create(
            tenant_id=tenant.tenant_id,
            kb_id=kb_id,
            title=payload.title,
            raw_content=payload.content,
        )

    async def ingest(
        self, tenant: Tenant, kb_id: uuid.UUID, payload: DocumentCreate
    ) -> Document:
        """同步路径：建行后立刻索引，接口要等到 status 变成 1 或 2 才返回。"""
        doc = await self.create_pending(tenant, kb_id, payload)
        await self.index_document(doc.document_id)
        await self.db.refresh(doc)
        return doc

    async def index_document(
        self, document_id: uuid.UUID, *, mark_failed: bool = True
    ) -> None:
        """对一个已存在的文档做索引：切块 → embedding → 写块 → 写 ES。

        mark_failed=False 时只把异常抛出去，状态交给调用方（Celery 任务）决定：
        要重试的话不能先把文档标成失败。
        """
        doc = await self.repo.get_by_document_id(document_id)
        if doc is None:
            raise ValueError(f"文档不存在：{document_id}")

        try:
            pieces = chunk_markdown(
                doc.raw_content, settings.chunk_size, settings.table_max_rows_per_chunk
            )
            if not pieces:
                raise ValueError("文档内容切块后为空")

            # 只有送 embedding 的输入拼 header，落库的 content 保持原文
            vectors = await embed_texts([self._embedding_text(piece) for piece in pieces])
            chunks = self._build_chunks(doc, pieces, vectors)
            await self.repo.replace_chunks(doc.document_id, chunks)
            await self.repo.mark_ready(doc.document_id, len(pieces))
            await self._sync_keyword_index(doc, chunks)
        except Exception as exc:
            if mark_failed:
                await self.repo.mark_failed(doc.document_id, str(exc))
            raise

    async def prepare_reindex(self, tenant: Tenant, kb_id: uuid.UUID) -> list[Document]:
        """清库重建：把这个库的文档状态全部拨回处理中，交给调用方重新排队。

        块的清理不用单独做：每篇文档索引时会 replace_chunks 先删自己的旧块。
        """
        kb = await self.kb_repo.get(tenant.tenant_id, kb_id)
        if kb is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")

        await self.quota.check_reindex(tenant)

        docs = await self.repo.list_by_kb(tenant.tenant_id, kb_id)
        for doc in docs:
            await self.repo.reset_for_reindex(doc.document_id)
        return docs

    async def _sync_keyword_index(self, doc: Document, chunks: list[Chunk]) -> None:
        """双写 ES。失败只记日志：关键词这一路可以降级，不能让入库整体失败。"""
        try:
            await keyword_search.ensure_index()
            await keyword_search.delete_document_chunks(doc.document_id)
            await keyword_search.index_chunks(chunks)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ES 写入失败，关键词检索降级：%s", exc)

    def _embedding_text(self, piece: ChunkPiece) -> str:
        """拼给 embedding 看的版本：章节路径 + 原文。没有标题的文档只有原文。"""
        header = " > ".join(piece.header_path)
        return f"{header}\n{piece.text}" if header else piece.text

    def _build_chunks(
        self, doc: Document, pieces: list[ChunkPiece], vectors: list[list[float]]
    ) -> list[Chunk]:
        return [
            Chunk(
                tenant_id=doc.tenant_id,
                kb_id=doc.kb_id,
                document_id=doc.document_id,
                chunk_index=index,
                content=piece.text,
                header_path=" > ".join(piece.header_path),
                embedding=vector,
                embedding_model=settings.embedding_model,
            )
            for index, (piece, vector) in enumerate(zip(pieces, vectors))
        ]
