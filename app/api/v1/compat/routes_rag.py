"""兼容层：检索（/rag/retrieve）、反馈（/rag/feedback）、多轮检索（/rag/research）。

前端打的 /rag/retrieve 参数是 profile 档位 + 一堆 options，
我们内部只有一个 SearchService（mode / rerank / include_context），
这里做一层「档位 → 参数」的翻译，再把结果拼成前端认识的 RetrieveData。
"""

import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_tenant
from app.api.v1.compat.response import (
    CODE_FEATURE_NOT_ALLOWED,
    CODE_PARAM_ERROR,
    CODE_QUOTA_EXCEEDED,
    fail,
    ok,
)
from app.api.v1.compat.serialize import ACTIVE_INDEX_VERSION
from app.core.config import settings
from app.db.session import get_db
from app.models.document import Document
from app.models.feedback import Feedback
from app.models.tenant import Tenant
from app.schemas.search import SearchHit, SearchRequest
from app.services.search_service import SearchService
from app.tenant.plan_resolver import PlanResolver

router = APIRouter(prefix="/api/v1/rag", tags=["compat"])

_MODE_MAP = {"bm25": "keyword", "vector": "vector", "hybrid": "hybrid"}


def _profile_params(profile: str, payload: dict) -> tuple[str, bool, bool]:
    """(mode, rerank, include_context)。"""
    if profile == "speed":
        return "vector", False, False
    if profile == "balanced":
        return "hybrid", False, False
    if profile == "quality":
        return "hybrid", True, True

    # custom：听用户自己填的高级参数
    options = payload.get("retrieval_options") or {}
    mode = _MODE_MAP.get(str(options.get("mode") or "hybrid"), "hybrid")
    rerank_options = payload.get("rerank_options") or {}
    rerank = bool(rerank_options.get("enabled", False))
    return mode, rerank, True


def _chunk_payload(
    hit: SearchHit,
    *,
    mode: str,
    title: str,
    kb_name: str,
    context: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "kb_id": str(hit.kb_id),
        "kb_name": kb_name,
        "document_id": str(hit.document_id),
        "chunk_id": str(hit.chunk_id),
        "title": title,
        "content": hit.content,
        "retrieval_text": None,
        "index_version": ACTIVE_INDEX_VERSION,
        "section_id": hit.header_path or None,
        "parent_section_id": None,
        "order_index": hit.chunk_index,
        "score": hit.score if hit.score is not None else 0.0,
        "vector_score": hit.score if mode in {"vector", "hybrid"} else None,
        "bm25_score": hit.score if mode == "keyword" else None,
        "vector_rank": None,
        "bm25_rank": None,
        "retrieval_source": mode,
        "rerank_score": hit.rerank_score,
        "metadata": {
            "heading_path": hit.header_path,
            "chunk_type": "text",
        },
        "context": context,
    }


def _context_payload(
    anchor: SearchHit,
    neighbors: list[SearchHit],
    titles: dict[uuid.UUID, str],
) -> dict[str, Any] | None:
    if not neighbors:
        return None
    ordered = sorted(neighbors, key=lambda item: item.chunk_index)
    return {
        "content": "\n\n".join(item.content for item in ordered),
        "chunk_ids": [str(item.chunk_id) for item in ordered],
        "sources": [
            {
                "chunk_id": str(item.chunk_id),
                "relation": "previous" if item.chunk_index < anchor.chunk_index else "next",
                "content": item.content,
                "document_id": str(item.document_id),
                "title": titles.get(item.document_id, ""),
                "metadata": {"heading_path": item.header_path},
            }
            for item in ordered
        ],
        "latency_ms": None,
        "degraded": False,
        "error": None,
    }


@router.post("/retrieve")
async def retrieve(
    payload: dict,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    started = time.perf_counter()
    query = str(payload.get("query") or "").strip()
    if not query:
        return fail(CODE_PARAM_ERROR, "query 不能为空")

    raw_kb_ids = payload.get("kb_ids") or (
        [payload.get("kb_id")] if payload.get("kb_id") else []
    )
    try:
        kb_ids = [uuid.UUID(str(item)) for item in raw_kb_ids if item]
    except ValueError:
        return fail(CODE_PARAM_ERROR, "kb_id 不合法")
    if not kb_ids:
        return fail(CODE_PARAM_ERROR, "kb_id 不能为空")

    profile = str(payload.get("profile") or "balanced")
    try:
        top_k = int(payload.get("top_k") or 5)
    except (TypeError, ValueError):
        return fail(CODE_PARAM_ERROR, "top_k 必须是整数")

    mode, rerank, include_context = _profile_params(profile, payload)
    log_id = str(uuid.uuid4())
    trace_id = str(uuid.uuid4())

    try:
        hits = await SearchService(db).search(
            tenant,
            SearchRequest(
                query=query,
                kb_ids=kb_ids,
                top_k=max(1, min(top_k, 50)),
                mode=mode,  # type: ignore[arg-type]
                include_context=include_context,
                rerank=rerank,
            ),
        )
    except HTTPException as exc:
        # 套餐/限流错误：HTTP 状态码转成前端认识的业务码
        code = CODE_QUOTA_EXCEEDED if exc.status_code == 429 else CODE_FEATURE_NOT_ALLOWED
        return fail(code, str(exc.detail))

    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    # 文档标题 / 知识库名字，前端卡片上要展示
    doc_ids = {hit.document_id for hit in hits}
    titles: dict[uuid.UUID, str] = {}
    kb_names: dict[uuid.UUID, str] = {}
    if doc_ids:
        rows = await db.execute(
            select(Document.document_id, Document.title, Document.kb_id).where(
                Document.document_id.in_(doc_ids)
            )
        )
        for document_id, title, kb_id in rows:
            titles[document_id] = title
            kb_names.setdefault(kb_id, "")
    if kb_names:
        from app.models.knowledge_base import KnowledgeBase

        kb_rows = await db.execute(
            select(KnowledgeBase.kb_id, KnowledgeBase.name).where(
                KnowledgeBase.kb_id.in_(list(kb_names))
            )
        )
        for kb_id, name in kb_rows:
            kb_names[kb_id] = name

    anchors = [hit for hit in hits if hit.role == "hit"]
    contexts = [hit for hit in hits if hit.role == "context"]
    neighbors_by_doc: dict[uuid.UUID, list[SearchHit]] = {}
    for item in contexts:
        neighbors_by_doc.setdefault(item.document_id, []).append(item)

    chunks = []
    for hit in anchors:
        neighbors = [
            item
            for item in neighbors_by_doc.get(hit.document_id, [])
            if item.chunk_index in (hit.chunk_index - 1, hit.chunk_index + 1)
        ]
        chunks.append(
            _chunk_payload(
                hit,
                mode=mode,
                title=titles.get(hit.document_id, ""),
                kb_name=kb_names.get(hit.kb_id, ""),
                context=_context_payload(hit, neighbors, titles),
            )
        )

    plan = PlanResolver.resolve_plan(tenant)
    rerank_enabled = any(hit.rerank_score is not None for hit in anchors)
    retrieval_meta = {
        "mode": mode,
        "fusion": "rrf" if mode == "hybrid" else None,
        "fusion_scope": "global" if mode == "hybrid" else None,
        "rrf_k": settings.rrf_k if mode == "hybrid" else None,
        "vector_store": "pgvector",
        "keyword_search": "elasticsearch" if mode in {"keyword", "hybrid"} else None,
        "vector_top_k": settings.vector_top_k if mode in {"vector", "hybrid"} else None,
        "bm25_top_k": settings.bm25_top_k if mode in {"keyword", "hybrid"} else None,
        "vector_count": len(anchors) if mode in {"vector", "hybrid"} else 0,
        "bm25_count": len(anchors) if mode in {"keyword", "hybrid"} else 0,
        "fused_count": len(anchors),
        "degraded": False,
        "degraded_reason": None,
        "cost_ms": latency_ms,
        "multi_kb": len(kb_ids) > 1,
        "kb_count": len(kb_ids),
        "kb_ids": [str(item) for item in kb_ids],
        "index_version": ACTIVE_INDEX_VERSION,
        "embedding_request_count": 1 if mode in {"vector", "hybrid"} else 0,
        "vector_request_count": 1 if mode in {"vector", "hybrid"} else 0,
        "bm25_request_count": 1 if mode in {"keyword", "hybrid"} else 0,
        "source_distribution": {"vector": len(anchors), "bm25": len(anchors)},
        "vector_latency_ms": None,
        "embedding_latency_ms": None,
        "vector_store_latency_ms": None,
        "bm25_latency_ms": None,
        "hybrid_latency_ms": latency_ms if mode == "hybrid" else None,
    }

    metadata = {
        "log_id": log_id,
        "trace_id": trace_id,
        "top_k": top_k,
        "vector_store": "pgvector",
        "latency_ms": latency_ms,
        "retrieval": retrieval_meta,
        "candidate_filter": None,
        "context": {
            "executed": include_context,
            "anchor_count": len(anchors),
            "expanded_anchor_count": sum(1 for chunk in chunks if chunk["context"]),
            "supplemental_chunk_count": len(contexts),
            "deduplicated_count": len(contexts),
            "latency_ms": 0,
            "degraded": False,
            "error": None,
        },
        "rerank": {
            "enabled": rerank_enabled,
            "provider": "qwen3-rerank" if rerank_enabled else "none",
            "llm_provider": None,
            "model": settings.rerank_model if rerank_enabled else None,
            "top_n": top_k if rerank_enabled else None,
            "candidate_count": len(anchors),
            "returned_count": len(anchors) if rerank_enabled else None,
            "latency_ms": None,
            "degraded": False,
            "error": None,
        },
        "evidence": {
            "enabled": False,
            "executed": False,
            "candidate_count": 0,
            "evidence_count": 0,
            "output_chars": 0,
            "budget_exceeded": False,
            "rerank_enabled": rerank_enabled,
            "context_sources_included": include_context,
            "status": None,
            "latency_ms": 0,
            "degraded": False,
            "error": None,
        },
        "query_processing": {
            "enabled": False,
            "strategy": "noop",
            "raw_query": query,
            "effective_query": query,
            "search_query": query,
            "latency_ms": 0,
            "synonym_expansions": [],
            "synonym_enabled": False,
            "synonym_applied": False,
            "degraded": False,
            "degraded_reason": None,
        },
        "tenant_policy": {
            "plan": plan.plan,
            "retrieve_profile": profile,
            "effective_mode": mode,
            "effective_rerank": rerank_enabled,
            "effective_evidence": False,
            "effective_query_rewrite": False,
            "rerank_disabled_reason": None,
            "evidence_disabled_reason": "not_implemented",
            "query_rewrite_disabled_reason": "not_implemented",
            "max_kb_per_retrieve": plan.limits.max_kb_per_retrieve,
            "actual_kb_count": len(kb_ids),
        },
    }

    return ok(
        {
            "query": query,
            "kb_id": str(kb_ids[0]),
            "kb_ids": [str(item) for item in kb_ids],
            "retrieved_chunks": chunks,
            "evidence_pack": None,
            "metadata": metadata,
        }
    )


@router.post("/feedback")
async def submit_feedback(
    payload: dict,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    trace_id = str(payload.get("trace_id") or "").strip()
    score = payload.get("score")
    if not trace_id:
        return fail(CODE_PARAM_ERROR, "trace_id 不能为空")
    if not isinstance(score, int) or not 1 <= score <= 5:
        return fail(CODE_PARAM_ERROR, "评分须在 1~5 之间")

    feedback = Feedback(
        tenant_id=tenant.tenant_id,
        trace_id=trace_id[:64],
        log_id=(str(payload.get("log_id"))[:64] if payload.get("log_id") else None),
        score=score,
        comment=payload.get("comment"),
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    return ok(
        {
            "feedback_id": str(feedback.feedback_id),
            "trace_id": feedback.trace_id,
            "log_id": feedback.log_id,
            "score": feedback.score,
        }
    )


@router.post("/research")
async def research(payload: dict) -> dict:
    """多轮检索（planner/decider/finalizer）本项目未实现，明确告知而不是假装成功。"""
    return fail(
        CODE_FEATURE_NOT_ALLOWED,
        "当前后端未实现 Research 多轮检索，请使用单轮检索",
    )
