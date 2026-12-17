from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# app/core/config.py 往上三层才是项目根（core -> app -> 项目根）
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "local"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5434/rag_center_rebuild"

    # 模型服务
    model_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model_api_key: str = ""
    embedding_model: str = "text-embedding-v4"
    embedding_dimensions: int = 1024
    embedding_batch_size: int = Field(default=10, ge=1, le=100)

    # 分块
    chunk_size: int = Field(default=800, ge=100)
    chunk_overlap: int = Field(default=100, ge=0)
    # 表格超过 chunk_size 时，每块最多放多少数据行（每块都会重复表头）
    table_max_rows_per_chunk: int = Field(default=10, ge=1, le=100)

    # 检索
    vector_top_k: int = Field(default=20, ge=1, le=50)
    bm25_top_k: int = Field(default=20, ge=1, le=50)
    rrf_k: int = Field(default=60, ge=1)
    top_k: int = Field(default=5, ge=1, le=50)

    # 精排（qwen3-rerank）。开关关闭或调用失败时，直接返回召回顺序
    rerank_enabled: bool = True
    rerank_base_url: str = ""
    rerank_api_key: str = ""
    rerank_model: str = "qwen3-rerank"
    rerank_timeout_seconds: int = 15
    # 送进精排的候选数量：召回 20 条 → 精排 → 取 top_k
    rerank_recall_k: int = Field(default=20, ge=1, le=50)

    # 关键词检索
    elasticsearch_url: str = "http://localhost:9201"
    elasticsearch_index: str = "rag_chunks"

    # Redis：db0 给限流，db1 给 Celery broker，db2 给任务结果，互不干扰
    redis_url: str = "redis://localhost:6380/0"
    celery_broker_url: str = "redis://localhost:6380/1"
    celery_result_backend: str = "redis://localhost:6380/2"

    # 评测判分用的 LLM（RAGAS 需要）。注意百炼的模型名区分大小写：qwen-plus 可用，Qwen-plus 会 404
    judge_model: str = "qwen-plus"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
