"""套餐预设：三档套餐各自的「功能开关」与「数量上限」。

照原项目 app/tenant/plan_presets.py 的做法：不建表，直接写成代码常量。
这样改额度等于改代码，走 git 评审，不会出现"库里被谁手动改过"的漂移。

和原项目的差异只有一处：我们没有检索档位（speed/balanced/quality），
也没有 evidence / query rewrite / research 这些功能，
所以 features 只保留我们真正有的两个开关，不写不存在的能力。
"""

from dataclasses import dataclass
from typing import Literal

PlanName = Literal["free", "standard", "pro"]

VALID_PLANS: frozenset[str] = frozenset({"free", "standard", "pro"})


@dataclass(frozen=True, slots=True)
class PlanFeatures:
    """套餐允许用哪些功能。"""

    # 是否允许 mode=hybrid（向量 + BM25 + RRF）
    hybrid_allowed: bool
    # 是否允许开精排（rerank=true）
    rerank_allowed: bool


@dataclass(frozen=True, slots=True)
class PlanLimits:
    """套餐的数量上限。"""

    # 每秒请求数
    retrieve_qps: int
    # 每天能检索多少次
    daily_retrieve_limit: int
    # 能建几个知识库
    max_kb: int
    # 单次检索能查几个知识库
    max_kb_per_retrieve: int
    # 单个知识库能放几篇文档
    max_documents_per_kb: int
    # 同时处于"处理中"的文档数（S15 接 Celery 之后才真正有意义）
    max_processing_documents: int


@dataclass(frozen=True, slots=True)
class PlanPreset:
    features: PlanFeatures
    limits: PlanLimits


PLAN_PRESETS: dict[str, PlanPreset] = {
    "free": PlanPreset(
        features=PlanFeatures(hybrid_allowed=False, rerank_allowed=False),
        limits=PlanLimits(
            retrieve_qps=3,
            daily_retrieve_limit=500,
            max_kb=1,
            max_kb_per_retrieve=1,
            max_documents_per_kb=30,
            max_processing_documents=1,
        ),
    ),
    "standard": PlanPreset(
        features=PlanFeatures(hybrid_allowed=True, rerank_allowed=False),
        limits=PlanLimits(
            retrieve_qps=10,
            daily_retrieve_limit=5_000,
            max_kb=5,
            max_kb_per_retrieve=3,
            max_documents_per_kb=200,
            max_processing_documents=2,
        ),
    ),
    "pro": PlanPreset(
        features=PlanFeatures(hybrid_allowed=True, rerank_allowed=True),
        limits=PlanLimits(
            retrieve_qps=50,
            daily_retrieve_limit=100_000,
            max_kb=50,
            max_kb_per_retrieve=5,
            max_documents_per_kb=5_000,
            max_processing_documents=10,
        ),
    ),
}
