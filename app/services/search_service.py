import asyncio
import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.chunk import Chunk
from app.models.tenant import Tenant
from app.providers.embedding.dashscope import embed_texts
from app.providers.keyword_search import elasticsearch as keyword_search
from app.providers.rerank import qwen3 as rerank_model
from app.providers.rerank.qwen3 import RerankError
from app.repositories.chunk_repository import ChunkRepository
from app.schemas.search import SearchHit, SearchRequest
from app.services.rate_limit_service import RateLimitService
from app.tenant.plan_resolver import PlanResolver

logger = logging.getLogger(__name__)

# 上下文恢复的总预算（字符），防止把一整篇文档都塞进 prompt
CONTEXT_MAX_CHARS = 1200


class SearchService:
    """检索：套餐校验 → 限流 → 向量 / 关键词 / RRF 融合 → 精排 → 上下文恢复。"""

    def __init__(self, db: AsyncSession) -> None:
        self.chunks = ChunkRepository(db)
        self.limits = RateLimitService()

    async def search(self, tenant: Tenant, payload: SearchRequest) -> list[SearchHit]:
        plan = PlanResolver.resolve_plan(tenant)

        # 1. 先看套餐允许不允许：这一步最便宜，也不该消耗限流额度
        if payload.mode == "hybrid" and not plan.features.hybrid_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{plan.plan} 套餐不支持 hybrid 混合检索",
            )
        if len(payload.kb_ids) > plan.limits.max_kb_per_retrieve:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"{plan.plan} 套餐单次最多检索 "
                    f"{plan.limits.max_kb_per_retrieve} 个知识库"
                ),
            )

        use_rerank = settings.rerank_enabled if payload.rerank is None else payload.rerank
        if use_rerank and not plan.features.rerank_allowed:
            # 显式要精排：这是"没买的功能"，403
            if payload.rerank is True:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"{plan.plan} 套餐不支持精排，请传 rerank=false",
                )
            # 没显式要、只是服务端默认开着：按套餐能力降级，不让免费用户连检索都用不了
            logger.info("套餐 %s 不含精排，已按召回顺序返回", plan.plan)
            use_rerank = False

        # 2. 再看这一秒 / 今天还有没有额度
        await self.limits.check_retrieve(
            tenant.tenant_id,
            qps_limit=plan.limits.retrieve_qps,
            daily_limit=plan.limits.daily_retrieve_limit,
        )

        # 精排要把「召回 20 条」缩小到「最终 top_k」，所以召回阶段放宽
        recall = payload
        if use_rerank:
            recall = payload.model_copy(
                update={"top_k": max(settings.rerank_recall_k, payload.top_k)}
            )

        if recall.mode == "hybrid":
            hits = await self._hybrid(tenant, recall)
        elif recall.mode == "keyword":
            hits = await self._keyword(tenant, recall)
        else:
            hits = await self._vector(tenant, recall)

        if use_rerank and len(hits) > 1:
            hits = await self._apply_rerank(payload.query, hits, payload.top_k)

        if payload.include_context and hits:
            hits = hits + await self._context_of(tenant, hits)

        # 3. 真正出了结果，才计入日检索量（失败请求不吃配额）
        await self.limits.record_retrieve_success(tenant.tenant_id)
        return hits

    async def _apply_rerank(
        self, query: str, hits: list[SearchHit], top_k: int
    ) -> list[SearchHit]:
        """交叉编码器重排：把 query 和每个候选一起过模型，拿 relevance_score。"""
        try:
            ranked = await rerank_model.rerank(
                query, [hit.content for hit in hits], len(hits)
            )
        except RerankError as exc:
            # 降级：精排只是加分项，失败就按召回顺序返回，不让检索整体失败
            logger.warning("精排失败，降级为召回顺序：%s", exc)
            return hits[:top_k]

        return [
            hits[index].model_copy(update={"rerank_score": round(score, 4)})
            for index, score in ranked
        ][:top_k]

    async def _context_of(self, tenant: Tenant, hits: list[SearchHit]) -> list[SearchHit]:
        """上下文恢复：把命中块的前后各一块补进来，标 role=context、不给分数。

        这些块只用于让生成阶段看到完整语义（表头、指代），不参与排序。
        """
        wanted: dict[uuid.UUID, set[int]] = {}
        for hit in hits:
            wanted.setdefault(hit.document_id, set()).update(
                {hit.chunk_index - 1, hit.chunk_index + 1}
            )

        hit_ids = {hit.chunk_id for hit in hits}
        contexts: list[SearchHit] = []
        budget = CONTEXT_MAX_CHARS

        for document_id, indexes in wanted.items():
            rows = await self.chunks.list_neighbors(
                tenant.tenant_id, document_id, sorted(i for i in indexes if i >= 0)
            )
            for chunk in sorted(rows, key=lambda item: item.chunk_index):
                if chunk.chunk_id in hit_ids or budget <= 0:
                    continue
                if len(chunk.content) > budget:
                    continue
                budget -= len(chunk.content)
                contexts.append(self._hit(chunk, score=None, role="context"))

        return contexts

    async def _vector(self, tenant: Tenant, payload: SearchRequest) -> list[SearchHit]:
        # 只 embed 一条 query，也要走同一个模型，否则向量不在同一空间
        query_vector = (await embed_texts([payload.query]))[0]

        rows = await self.chunks.search_similar(
            tenant_id=tenant.tenant_id,
            kb_ids=payload.kb_ids,
            query_vector=query_vector,
            top_k=payload.top_k,
        )
        return [self._hit(chunk, score=1 - distance) for chunk, distance in rows]

    async def _keyword(self, tenant: Tenant, payload: SearchRequest) -> list[SearchHit]:
        matched = await keyword_search.search_chunks(
            query=payload.query,
            tenant_id=tenant.tenant_id,
            kb_ids=payload.kb_ids,
            top_k=payload.top_k,
        )
        if not matched:
            return []

        contents = await self.chunks.list_by_ids(
            tenant.tenant_id, [chunk_id for chunk_id, _ in matched]
        )
        # 按 ES 给的顺序输出；BM25 分数和余弦相似度不同量纲，不能混着比
        return [
            self._hit(contents[chunk_id], score=score)
            for chunk_id, score in matched
            if chunk_id in contents
        ]

    async def _hybrid(self, tenant: Tenant, payload: SearchRequest) -> list[SearchHit]:
        """RRF：只用排名，不用原始分数，所以两路量纲不同也能合。"""
        # 两路同时发；某一路挂掉时不让整个检索失败（降级到另一路）
        results = await asyncio.gather(
            self._vector(tenant, payload),
            self._keyword(tenant, payload),
            return_exceptions=True,
        )
        vector_hits = self._or_empty(results[0], "向量路")
        keyword_hits = self._or_empty(results[1], "关键词路")

        k = settings.rrf_k
        fused: dict[uuid.UUID, float] = {}
        hits: dict[uuid.UUID, SearchHit] = {}

        for rank_list in (vector_hits, keyword_hits):
            for rank, hit in enumerate(rank_list, start=1):
                hits.setdefault(hit.chunk_id, hit)
                fused[hit.chunk_id] = fused.get(hit.chunk_id, 0.0) + 1 / (k + rank)

        ordered = sorted(fused.items(), key=lambda item: item[1], reverse=True)
        # 融合分要写回 score：原对象里存的是单路分数，直接返回会误导调用方
        return [
            hits[chunk_id].model_copy(update={"score": round(score, 6)})
            for chunk_id, score in ordered[: payload.top_k]
        ]

    def _or_empty(self, result, name: str) -> list[SearchHit]:
        if isinstance(result, BaseException):
            logger.warning("%s 异常，已降级：%s", name, result)
            return []
        return result

    def _hit(
        self, chunk: Chunk, score: float | None, role: str = "hit"
    ) -> SearchHit:
        return SearchHit(
            chunk_id=chunk.chunk_id,
            kb_id=chunk.kb_id,
            document_id=chunk.document_id,
            chunk_index=chunk.chunk_index,
            header_path=chunk.header_path,
            content=chunk.content,
            score=None if score is None else round(score, 4),
            role=role,
        )
