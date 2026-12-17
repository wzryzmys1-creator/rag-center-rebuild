"""评测指标：字符串判分（确定性）+ 可选 RAGAS 语义判分。

判分规则照原项目 eval/core/runner.py::_ranking_qrels：
    文档不匹配 expected_documents        -> grade 0
    文档匹配 + header_path 命中 gold 标题 -> grade 3
    文档匹配 + 标题不命中                 -> grade 2
"""

import math
import re
from typing import Any

from eval.core.models import EvalCase

_STRIP_RE = re.compile(r"[\s\d.。、_\-·]+")


def normalize(text: str) -> str:
    """去掉空格、数字、标点，便于「2. 发货 SLA」和「发货 SLA」互相匹配。"""
    return _STRIP_RE.sub("", str(text or "")).casefold()


def normalize_document(name: str) -> str:
    """文档名只去后缀和空白：仓储物流与发货履约SLA.md -> 仓储物流与发货履约sla"""
    stem = str(name or "").strip().removesuffix(".md").removesuffix(".markdown")
    return "".join(stem.casefold().split())


def grade_hit(case: EvalCase, title: str, header_path: str) -> int:
    expected_documents = {normalize_document(item) for item in case.expected_documents}
    if normalize_document(title) not in expected_documents:
        return 0
    expected_headings = [normalize(item) for item in case.expected_headings if item.strip()]
    if not expected_headings:
        return 2
    normalized_header = normalize(header_path)
    return 3 if any(item in normalized_header for item in expected_headings) else 2


def gold_units(case: EvalCase) -> list[str]:
    """一条样本「应该召回几项」：有标题就用标题，没有就退化成文档。"""
    headings = [item for item in case.expected_headings if item.strip()]
    return headings or list(case.expected_documents)


def compute_case_metrics(case: EvalCase, hits: list[dict[str, Any]], top_k: int) -> dict[str, Any]:
    top = hits[:top_k]
    gold = [normalize(item) for item in gold_units(case)]

    # 每个 gold 单元是否被 top-k 里某个 grade>=3 的块覆盖
    covered: set[str] = set()
    first_relevant_rank: int | None = None
    grades: list[int] = []

    for rank, hit in enumerate(top, start=1):
        grade = int(hit.get("grade") or 0)
        grades.append(grade)
        if grade >= 2 and first_relevant_rank is None:
            first_relevant_rank = rank
        if grade >= 3:
            header = normalize(hit.get("header_path") or "")
            for unit in gold:
                if unit and unit in header:
                    covered.add(unit)

    # 没有标题的样本（gold 是文档名）：文档命中即算覆盖
    if not case.expected_headings:
        if any(grade >= 2 for grade in grades):
            covered = set(gold)

    recall = len(covered) / len(gold) if gold else None
    hit_at_k = 1.0 if first_relevant_rank is not None else 0.0
    mrr = 1.0 / first_relevant_rank if first_relevant_rank else 0.0
    ndcg = ndcg_at_k(grades)

    return {
        "recall_at_k": recall,
        "hit_at_k": hit_at_k,
        "mrr": round(mrr, 4),
        "ndcg_at_k": ndcg,
        "first_relevant_rank": first_relevant_rank,
        "gold_units": len(gold),
        "covered_units": len(covered),
    }


def ndcg_at_k(grades: list[int], k: int = 10) -> float | None:
    """DCG@k / IDCG@k，增益用 2^grade - 1，折扣用 log2(rank+1)。"""
    if not grades:
        return None
    top = grades[:k]
    # IDCG 用的是「理想排序」：把同样的等级分从高到低排
    ideal = sorted(grades, reverse=True)[:k]
    idcg = _dcg(ideal)
    return round(_dcg(top) / idcg, 4) if idcg else None


def _dcg(grades: list[int]) -> float:
    return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(grades, start=1))


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [row for row in rows if row.get("error") is None]
    failed = len(rows) - len(ok)
    metrics = {key: [] for key in ("recall_at_k", "hit_at_k", "mrr", "ndcg_at_k", "latency_ms")}
    for row in ok:
        for key in metrics:
            value = row.get(key)
            if value is not None:
                metrics[key].append(float(value))
    summary = {f"{key}_mean": _mean(values) for key, values in metrics.items()}
    summary["cases"] = len(ok)
    summary["failed_cases"] = failed
    return summary


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None
