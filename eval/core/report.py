"""把一次评测的结果写成 markdown 报告 + 多实验对比表。"""

import json
from pathlib import Path
from typing import Any


def build_comparison(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    names = list(results)
    keys = [
        "recall_at_k_mean",
        "hit_at_k_mean",
        "mrr_mean",
        "ndcg_at_k_mean",
        "context_recall",
        "context_precision",
        "latency_ms_mean",
    ]
    table = {name: {key: results[name]["summary"].get(key, "—") for key in keys} for name in names}
    baseline = names[0] if names else None
    deltas: dict[str, dict[str, float | None]] = {}
    if baseline:
        for name in names[1:]:
            deltas[name] = {
                key: (
                    round(table[name][key] - table[baseline][key], 4)
                    if isinstance(table[name][key], (int, float))
                    and isinstance(table[baseline][key], (int, float))
                    else None
                )
                for key in keys
            }
    return {"baseline": baseline, "table": table, "deltas": deltas}


def write_comparison(path: Path, results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    comparison = build_comparison(results)
    path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
    return comparison


def write_report(
    path: Path,
    dataset_name: str,
    results: dict[str, dict[str, Any]],
    comparison: dict[str, Any],
) -> None:
    keys = [
        "recall_at_k_mean",
        "hit_at_k_mean",
        "mrr_mean",
        "ndcg_at_k_mean",
        "context_recall",
        "context_precision",
        "latency_ms_mean",
    ]
    labels = {
        "recall_at_k_mean": "Recall@k",
        "hit_at_k_mean": "Hit@k",
        "mrr_mean": "MRR",
        "ndcg_at_k_mean": "nDCG@k",
        "context_recall": "RAGAS 召回",
        "context_precision": "RAGAS 精确",
        "latency_ms_mean": "平均延迟(ms)",
    }

    lines = [f"# 检索评测报告 · {dataset_name}", ""]

    lines.append("## 汇总对比")
    lines.append("")
    lines.append("| 实验 | " + " | ".join(labels[key] for key in keys) + " | 题数 |")
    lines.append("|---|" + "---|" * len(keys) + "---|")
    for name, summary in results.items():
        cells = []
        for key in keys:
            value = summary["summary"].get(key)
            cells.append("—" if not isinstance(value, (int, float)) else f"{value:.4f}")
        lines.append(
            f"| {name} | " + " | ".join(cells) + f" | {summary['summary'].get('cases', 0)} |"
        )
    lines.append("")

    baseline = comparison.get("baseline")
    if baseline and comparison.get("deltas"):
        lines.append(f"## 相对基线（{baseline}）的变化")
        lines.append("")
        lines.append("| 实验 | " + " | ".join(labels[key] for key in keys) + " |")
        lines.append("|---|" + "---|" * len(keys))
        for name, delta in comparison["deltas"].items():
            cells = [("—" if delta.get(key) is None else f"{delta[key]:+.4f}") for key in keys]
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        lines.append("")

    lines.append("## 逐题明细（按实验）")
    for name, summary in results.items():
        lines.append("")
        lines.append(f"### {name}")
        lines.append("")
        lines.append("| case | recall | hit | MRR | nDCG | top1 命中标题 |")
        lines.append("|---|---|---|---|---|---|")
        for row in summary["rows"]:
            top1 = next((item for item in row["contexts"] if item["role"] == "hit"), None)
            top1_text = (top1["header_path"] or top1["title"]) if top1 else "—"
            recall = "—" if row["recall_at_k"] is None else f"{row['recall_at_k']:.2f}"
            lines.append(
                f"| {row['case_id']} | {recall} | {row['hit_at_k']:.0f} | "
                f"{row['mrr']:.2f} | {row['ndcg_at_k'] or 0:.2f} | {top1_text} |"
            )
    lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
