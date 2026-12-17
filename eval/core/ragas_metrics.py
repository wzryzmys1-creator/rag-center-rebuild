"""RAGAS 语义判分：context_recall / context_precision。

我们不做答案生成，所以 response 直接用 ground_truth 填 —— 这样判的是
「召回的上下文是否足以覆盖标准答案」，与检索中台的定位一致。
"""

import warnings
from typing import Any

from app.core.config import settings
from eval.core.models import EvalCase

warnings.filterwarnings("ignore", category=DeprecationWarning)


def _build_judge():
    from openai import AsyncOpenAI
    from ragas.embeddings import OpenAIEmbeddings
    from ragas.llms import llm_factory

    client = AsyncOpenAI(
        base_url=settings.model_base_url,
        api_key=settings.model_api_key,
        timeout=180,
    )
    llm = llm_factory(settings.judge_model, client=client)
    embeddings = OpenAIEmbeddings(client=client, model=settings.embedding_model)
    return llm, embeddings


def score_cases(cases: list[EvalCase], contexts_by_case: dict[str, list[str]]) -> dict[str, Any]:
    """给每条样本打分，返回 {"mean": {...}, "per_case": [...]}。"""
    from ragas import EvaluationDataset, RunConfig, SingleTurnSample, evaluate
    from ragas.metrics import LLMContextPrecisionWithReference, LLMContextRecall

    samples = [
        SingleTurnSample(
            user_input=case.question,
            retrieved_contexts=contexts_by_case.get(case.id, []),
            # 我们不做生成，response 用标准答案代替：判的是「上下文够不够回答」
            response=case.ground_truth,
            reference=case.ground_truth,
        )
        for case in cases
        if contexts_by_case.get(case.id)
    ]
    if not samples:
        return {"mean": {"context_recall": None, "context_precision": None}, "per_case": []}

    llm, embeddings = _build_judge()
    result = evaluate(
        dataset=EvaluationDataset(samples=samples),
        metrics=[LLMContextRecall(), LLMContextPrecisionWithReference()],
        llm=llm,
        embeddings=embeddings,
        raise_exceptions=False,
        show_progress=False,
        # 默认 16 并发会把百炼打超时，压到 2 并发 + 180s 超时，宁可慢也别出 NaN
        run_config=RunConfig(max_workers=2, timeout=180, max_retries=3, max_wait=30),
    )

    # 注意列名：ragas 会给 precision 加前缀，直接取 "context_precision" 会是 None
    frame = result.to_pandas()
    per_case = [
        {
            "context_recall": _maybe_float(row.get("context_recall")),
            "context_precision": _maybe_float(
                row.get("llm_context_precision_with_reference")
            ),
        }
        for _, row in frame.iterrows()
    ]
    recalls = [item["context_recall"] for item in per_case if item["context_recall"] is not None]
    precisions = [
        item["context_precision"] for item in per_case if item["context_precision"] is not None
    ]
    return {
        "mean": {
            "context_recall": round(sum(recalls) / len(recalls), 4) if recalls else None,
            "context_precision": (
                round(sum(precisions) / len(precisions), 4) if precisions else None
            ),
            # 有效样本数：低于总题数说明有判分失败，平均分只代表这个子集
            "ragas_valid_cases": max(len(recalls), len(precisions)),
            "ragas_total_cases": len(per_case),
        },
        "per_case": per_case,
    }


def _maybe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else round(number, 4)  # NaN 判空
