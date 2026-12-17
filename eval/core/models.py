from typing import Literal

from pydantic import BaseModel, Field


class EvalCase(BaseModel):
    id: str
    question: str
    # 标准答案原文（给 RAGAS 之类的语义判分用；字符串判分不需要）
    ground_truth: str = ""
    expected_documents: list[str] = Field(default_factory=list)
    expected_headings: list[str] = Field(default_factory=list)
    case_type: str | None = None
    tags: list[str] = Field(default_factory=list)


class EvalDataset(BaseModel):
    name: str
    version: str
    kb_id: str
    kb_name: str = ""
    corpus_hash: str | None = None
    cases: list[EvalCase]


class ExperimentConfig(BaseModel):
    """一次实验 = 一组参数。消融就是只改其中一个字段，其余不动。"""

    name: str
    description: str = ""
    mode: Literal["vector", "keyword", "hybrid"] = "hybrid"
    # None 表示跟随服务端配置（rerank_enabled）
    rerank: bool | None = None
    top_k: int = 5
    include_context: bool = False
    concurrency: int = 3
    with_ragas: bool = False
