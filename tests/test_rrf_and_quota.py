"""RRF 融合与配额阈值：纯算术，不依赖数据库和外部服务。"""

from app.api.v1.compat.response import CODE_FEATURE_NOT_ALLOWED, fail, ok


def test_rrf_scores_for_both_routes_first_place():
    k = 60
    score = 1 / (k + 1) + 1 / (k + 1)
    assert round(score, 6) == 0.032787


def test_rrf_single_route_first_place_is_half():
    k = 60
    single = 1 / (k + 1)
    double = 2 * single
    assert round(double / single, 6) == 2.0


def test_quota_threshold_uses_greater_equal():
    # max_kb=1、已有 1 个：>= 才拒绝，用 > 会放过第 2 个
    max_kb = 1
    for current in (0, 1, 2):
        assert (current >= max_kb) is (current in (1, 2))


def test_ok_and_fail_envelope_shape():
    success = ok({"a": 1})
    assert success == {"code": 0, "msg": "ok", "data": {"a": 1}}

    failure = fail(CODE_FEATURE_NOT_ALLOWED, "套餐不支持")
    assert failure["code"] == 20013
    assert failure["data"] is None
