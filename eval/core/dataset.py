import json
from pathlib import Path

from eval.core.models import EvalCase, EvalDataset, ExperimentConfig


def load_dataset(path: Path) -> EvalDataset:
    payload = json.loads(path.read_text(encoding="utf-8"))
    dataset = EvalDataset.model_validate(payload)
    if not dataset.cases:
        raise ValueError(f"数据集为空：{path}")
    if not dataset.kb_id:
        raise ValueError(f"数据集缺少 kb_id，先跑 eval/import_corpus.py：{path}")
    return dataset


def load_experiment(path: Path) -> ExperimentConfig:
    return ExperimentConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))


def load_experiments(directory: Path) -> list[ExperimentConfig]:
    configs = [load_experiment(path) for path in sorted(directory.glob("*.json"))]
    if not configs:
        raise ValueError(f"没有实验配置：{directory}")
    return configs


def cases_by_id(dataset: EvalDataset) -> dict[str, EvalCase]:
    return {case.id: case for case in dataset.cases}
