import uuid
from typing import Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    kb_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    top_k: int = Field(default=5, ge=1, le=50)
    # vector / keyword 单路；hybrid = RRF 融合
    mode: Literal["vector", "keyword", "hybrid"] = "vector"
    # 是否补前后相邻块（上下文恢复），补进来的条目标 role=context
    include_context: bool = False
    # 精排开关；不传则跟随配置 rerank_enabled
    rerank: bool | None = None


class SearchHit(BaseModel):
    chunk_id: uuid.UUID
    kb_id: uuid.UUID
    document_id: uuid.UUID
    chunk_index: int
    # 这一块的出处：如 "套餐配额 > QPS 上限"，供展示与引用
    header_path: str = ""
    content: str
    # 对外只暴露相似度（0~1，越大越像），不暴露原始距离；上下文条目没有分数
    score: float | None = None
    # hit = 检索命中；context = 为恢复上下文补进来的相邻块，不参与排序
    role: Literal["hit", "context"] = "hit"
    # 精排分（0~1），只有开启精排的命中项才有；score 仍是召回分，两者不混用
    rerank_score: float | None = None


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
