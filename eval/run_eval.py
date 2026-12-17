"""评测入口：跑一组实验，落盘 results/ 与 reports/。

用法：
    .\\.venv\\Scripts\\python.exe eval\\run_eval.py
    .\\.venv\\Scripts\\python.exe eval\\run_eval.py --experiments vector keyword
"""

import argparse
import asyncio
import json
import selectors
import sys
from datetime import datetime
from pathlib import Path

from eval.core.dataset import load_dataset, load_experiments
from eval.core.metrics import aggregate
from eval.core.report import write_comparison, write_report
from eval.core.runner import run_experiment

EVAL_ROOT = Path(__file__).parent


async def run(experiment_names: list[str] | None, dataset_path: Path) -> int:
    dataset = load_dataset(dataset_path)
    all_configs = load_experiments(EVAL_ROOT / "configs" / "experiments")
    configs = (
        [config for config in all_configs if config.name in experiment_names]
        if experiment_names
        else all_configs
    )
    if not configs:
        print(f"没有匹配的实验配置：{experiment_names}")
        return 1

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = EVAL_ROOT / "results" / f"{stamp}_eval"
    run_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict] = {}
    for config in configs:
        print(f"\n=== {config.name} | mode={config.mode} rerank={config.rerank} "
              f"top_k={config.top_k} ===")
        rows = await run_experiment(dataset, config)
        summary = aggregate(rows)
        if config.with_ragas:
            # 语义判分放在字符串指标之后：它要逐题调 LLM，慢且贵
            from eval.core.ragas_metrics import score_cases

            contexts_by_case = {
                row["case_id"]: [item["content"] for item in row["contexts"] if item["role"] == "hit"]
                for row in rows
            }
            ragas_result = score_cases(
                [case for case in dataset.cases if case.id in contexts_by_case],
                contexts_by_case,
            )
            summary.update(ragas_result["mean"])
            by_id = dict(zip(contexts_by_case, ragas_result["per_case"], strict=False))
            for row in rows:
                row.update(by_id.get(row["case_id"], {}))
        results[config.name] = {"config": config.model_dump(), "summary": summary, "rows": rows}

        (run_dir / f"{config.name}.raw.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )
        (run_dir / f"{config.name}.metrics.json").write_text(
            json.dumps({"summary": summary, "config": config.model_dump()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"  recall={summary['recall_at_k_mean']} hit={summary['hit_at_k_mean']} "
            f"mrr={summary['mrr_mean']} ndcg={summary['ndcg_at_k_mean']} "
            f"latency={summary['latency_ms_mean']}ms failed={summary['failed_cases']}"
        )

    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "dataset": {"name": dataset.name, "version": dataset.version,
                            "kb_id": dataset.kb_id, "cases": len(dataset.cases),
                            "corpus_hash": dataset.corpus_hash},
                "experiments": [config.model_dump() for config in configs],
                "created_at": stamp,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    comparison = write_comparison(run_dir / "comparison.json", results)
    report_path = EVAL_ROOT / "reports" / f"{stamp}_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    write_report(report_path, f"{dataset.name} {dataset.version}", results, comparison)

    print(f"\n结果目录：{run_dir}")
    print(f"报告：{report_path}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--experiments", nargs="*", default=None)
    parser.add_argument(
        "--dataset", default=str(EVAL_ROOT / "datasets" / "ecommerce_golden.json")
    )
    args = parser.parse_args()
    code = asyncio.run(
        run(args.experiments, Path(args.dataset)),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
