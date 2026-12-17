"""兼容层的数据整形：把我们的模型拼成原项目前端认识的 JSON 结构。"""

import uuid
from datetime import datetime
from typing import Any

from app.models.document import Document
from app.models.knowledge_base import KnowledgeBase
from app.models.tenant import Tenant
from app.tenant.plan_presets import PlanPreset
from app.tenant.plan_resolver import PlanContext

# 我们没有多版本索引，统一对外报一个固定的版本号
ACTIVE_INDEX_VERSION = "v1"

# 套餐能选哪些检索档位（原项目语义：free 只能 speed）
PROFILES_BY_PLAN: dict[str, list[str]] = {
    "free": ["speed"],
    "standard": ["speed", "balanced", "custom"],
    "pro": ["speed", "balanced", "quality", "custom"],
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def auth_me(
    tenant: Tenant,
    plan: PlanContext,
    preset: PlanPreset,
    *,
    key_prefix: str | None,
    key_name: str | None,
    kb_count: int,
    retrieve_daily: int,
) -> dict[str, Any]:
    """前端只认这几个字段名，注意 retrieve_daily 不是 daily_retrieve_limit。"""
    return {
        "tenant_id": tenant.tenant_id,
        "tenant_name": tenant.name,
        "key_prefix": key_prefix,
        "key_name": key_name,
        "plan": plan.plan,
        "features": {
            "allowed_profiles": PROFILES_BY_PLAN.get(plan.plan, ["speed"]),
            "hybrid_allowed": plan.features.hybrid_allowed,
            "rerank_allowed": plan.features.rerank_allowed,
            # 这三项我们没有实现，一律 false，前端据此禁用对应开关
            "evidence_allowed": False,
            "query_rewrite_allowed": False,
            "research_allowed": False,
        },
        "limits": {
            "retrieve_qps": plan.limits.retrieve_qps,
            "retrieve_daily": plan.limits.daily_retrieve_limit,
            "max_kb": plan.limits.max_kb,
            "max_kb_per_retrieve": plan.limits.max_kb_per_retrieve,
            "max_documents_per_kb": plan.limits.max_documents_per_kb,
            "max_processing_documents": plan.limits.max_processing_documents,
        },
        "usage": {"kb_count": kb_count, "retrieve_daily": retrieve_daily},
    }


def kb_brief(kb: KnowledgeBase) -> dict[str, Any]:
    return {
        "kb_id": str(kb.kb_id),
        "name": kb.name,
        "tenant_id": kb.tenant_id,
        "created_at": _iso(kb.created_at),
    }


def document_item(doc: Document) -> dict[str, Any]:
    return {
        "document_id": str(doc.document_id),
        "title": doc.title,
        "status": doc.status,
        "chunk_count": doc.chunk_count,
        "error_message": doc.error_message,
        "created_at": _iso(doc.created_at),
    }


def kb_detail(kb: KnowledgeBase, documents: list[Document]) -> dict[str, Any]:
    return {
        "kb_id": str(kb.kb_id),
        "tenant_id": kb.tenant_id,
        "name": kb.name,
        "description": kb.description,
        "settings": {},
        "active_index_version": ACTIVE_INDEX_VERSION,
        "document_count": len(documents),
        "created_at": _iso(kb.created_at),
        "updated_at": _iso(kb.created_at),
    }


def kb_tree_item(kb: KnowledgeBase, documents: list[Document]) -> dict[str, Any]:
    """我们没有 index_version 体系，但前端文件树按它分组，这里合成一个版本。"""
    return {
        "kb_id": str(kb.kb_id),
        "name": kb.name,
        "description": kb.description,
        "active_index_version": ACTIVE_INDEX_VERSION,
        "created_at": _iso(kb.created_at),
        "documents": [document_item(doc) for doc in documents],
        "index_versions": [
            {
                "version": ACTIVE_INDEX_VERSION,
                "status": "active",
                "is_current": True,
                "document_count": len(documents),
                "chunk_count": sum(doc.chunk_count for doc in documents),
                "created_at": _iso(kb.created_at),
                "completed_at": None,
                "documents": [document_item(doc) for doc in documents],
            }
        ],
    }


def tenant_tree(
    tenant: Tenant,
    items: list[tuple[KnowledgeBase, list[Document]]],
) -> list[dict[str, Any]]:
    return [
        {
            "tenant_id": tenant.tenant_id,
            "knowledge_bases": [kb_tree_item(kb, docs) for kb, docs in items],
        }
    ]


def parse_uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (ValueError, TypeError):
        return None
