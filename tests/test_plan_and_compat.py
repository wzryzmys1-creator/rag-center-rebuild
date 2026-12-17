"""套餐解析、前端档位映射、鉴权 header 兼容的单元测试。"""

from app.api.deps import _from_bearer
from app.api.v1.compat.routes_rag import _profile_params
from app.models.tenant import Tenant
from app.tenant.plan_presets import PLAN_PRESETS, VALID_PLANS
from app.tenant.plan_resolver import PlanResolver


def _tenant(plan: str) -> Tenant:
    return Tenant(tenant_id="t", name="测试", plan=plan)


def test_unknown_plan_falls_back_to_free():
    plan = PlanResolver.resolve_plan(_tenant("enterprise-chaos"))
    assert plan.plan == "free"
    assert plan.limits.max_kb == PLAN_PRESETS["free"].limits.max_kb


def test_plan_limits_match_presets():
    assert PlanResolver.resolve_plan(_tenant("free")).limits.retrieve_qps == 3
    assert PlanResolver.resolve_plan(_tenant("standard")).limits.daily_retrieve_limit == 5_000
    assert PlanResolver.resolve_plan(_tenant("pro")).features.rerank_allowed is True


def test_valid_plans_cover_presets():
    assert VALID_PLANS == set(PLAN_PRESETS)


def test_profile_speed_is_vector_without_rerank():
    assert _profile_params("speed", {}) == ("vector", False, False)


def test_profile_balanced_is_hybrid_without_rerank():
    assert _profile_params("balanced", {}) == ("hybrid", False, False)


def test_profile_quality_enables_rerank_and_context():
    assert _profile_params("quality", {}) == ("hybrid", True, True)


def test_profile_custom_maps_bm25_to_keyword():
    mode, rerank, _ = _profile_params(
        "custom",
        {
            "retrieval_options": {"mode": "bm25"},
            "rerank_options": {"enabled": True},
        },
    )
    assert mode == "keyword"
    assert rerank is True


def test_bearer_header_is_accepted():
    assert _from_bearer("Bearer rk_dev_demo_key") == "rk_dev_demo_key"
    assert _from_bearer("bearer   spaced_key  ") == "spaced_key"
    assert _from_bearer("Basic abc") is None
    assert _from_bearer(None) is None
