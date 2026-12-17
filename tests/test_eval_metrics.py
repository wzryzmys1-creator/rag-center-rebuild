"""评测判分规则测试：grade 0/2/3、Recall 分母、nDCG 上界。"""

from eval.core.metrics import compute_case_metrics, grade_hit, ndcg_at_k
from eval.core.models import EvalCase

CASE = EvalCase(
    id="q1",
    question="pro 套餐每天能检索多少次",
    ground_truth="pro 套餐每天上限 100000 次",
    expected_documents=["套餐配额.md"],
    expected_headings=["日检索量"],
)


def test_document_mismatch_is_grade_0():
    assert grade_hit(CASE, "会员体系.md", "套餐配额 > 日检索量") == 0


def test_document_match_without_heading_is_grade_2():
    assert grade_hit(CASE, "套餐配额.md", "套餐配额 > QPS 上限") == 2


def test_document_and_heading_match_is_grade_3():
    assert grade_hit(CASE, "套餐配额.md", "套餐配额 > 日检索量") == 3


def test_heading_match_ignores_numbering_and_spaces():
    # gold 里写「2. 发货 SLA」，块里的 header 可能写成「发货SLA」，应视为同一条
    case = EvalCase(
        id="q2",
        question="发货时效",
        expected_documents=["物流.md"],
        expected_headings=["2. 发货 SLA"],
    )
    assert grade_hit(case, "物流.md", "物流 > 发货SLA") == 3


def test_recall_denominator_is_gold_units_not_case_count():
    hits = [
        {"grade": 3, "header_path": "套餐配额 > 日检索量"},
        {"grade": 0, "header_path": "会员体系 > 积分"},
    ]
    metrics = compute_case_metrics(CASE, hits, top_k=5)
    # gold 只有 1 个标题，命中它就是 1.0，而不是 1/2
    assert metrics["recall_at_k"] == 1.0
    assert metrics["hit_at_k"] == 1.0
    assert metrics["mrr"] == 1.0


def test_mrr_uses_first_relevant_rank():
    hits = [
        {"grade": 0, "header_path": "别的文档"},
        {"grade": 2, "header_path": "套餐配额 > QPS 上限"},
    ]
    metrics = compute_case_metrics(CASE, hits, top_k=5)
    assert metrics["first_relevant_rank"] == 2
    assert metrics["mrr"] == 0.5


def test_ndcg_never_exceeds_one():
    grades = [3, 2, 0, 0, 0]
    value = ndcg_at_k(grades)
    assert value is not None
    assert 0.0 <= value <= 1.0


def test_ndcg_perfect_ranking_is_one():
    assert ndcg_at_k([3, 2, 2, 0]) == 1.0
