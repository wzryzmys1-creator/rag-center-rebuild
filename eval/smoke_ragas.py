import asyncio
import selectors
import sys
from pathlib import Path

from eval.core.dataset import load_dataset
from eval.core.ragas_metrics import score_cases

EVAL_ROOT = Path(__file__).parent


async def main() -> None:
    dataset = load_dataset(EVAL_ROOT / "datasets" / "ecommerce_golden.json")
    case = dataset.cases[0]
    contexts = {case.id: [case.ground_truth, "这是一段与问题无关的内容，用来测试精确率。"]}
    result = score_cases([case], contexts)
    print("case:", case.id)
    print("question:", case.question)
    print("mean:", result["mean"])
    print("per_case:", result["per_case"])


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
    sys.exit(0)
