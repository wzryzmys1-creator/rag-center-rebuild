"""把原项目的 golden 数据集改造成重建版格式，并绑定我们的 kb_id。

用法：
    .\\.venv\\Scripts\\python.exe eval\\prepare_dataset.py
输出：
    eval/datasets/ecommerce_golden.json
"""

import json
from pathlib import Path

SRC = Path(r"e:\RAG center\rag-center\eval\datasets\golden_basic_20.json")
KB_INFO = Path(__file__).parent / "datasets" / "ecommerce_kb.json"
OUT = Path(__file__).parent / "datasets" / "ecommerce_golden.json"

SUITES = ("basic",)


def main() -> None:
    src = json.loads(SRC.read_text(encoding="utf-8"))
    kb = json.loads(KB_INFO.read_text(encoding="utf-8"))
    imported = set(kb["documents"])

    cases = []
    skipped = []
    for case in src["cases"]:
        if case.get("suite") not in SUITES:
            continue
        missing = [d for d in case.get("expected_documents", []) if d not in imported]
        if missing:
            skipped.append((case["id"], missing))
            continue
        cases.append(
            {
                "id": case["id"],
                "question": case["question"],
                "ground_truth": case.get("ground_truth", ""),
                "expected_documents": case["expected_documents"],
                "expected_headings": case.get("expected_headings", []),
                "case_type": case.get("case_type"),
                "tags": case.get("tags", []),
            }
        )

    payload = {
        "schema_version": "1.0",
        "name": "rebuild_golden",
        "version": "v1",
        "description": "原项目 ecommerce basic 题，绑定重建版评测知识库",
        "kb_id": kb["kb_id"],
        "kb_name": kb["kb_name"],
        "corpus_hash": kb.get("corpus_hash"),
        "suites": {"basic": [case["id"] for case in cases]},
        "cases": cases,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写入 {OUT.name}：{len(cases)} 题")
    if skipped:
        print(f"跳过 {len(skipped)} 题（语料缺失）：{skipped}")


if __name__ == "__main__":
    main()
