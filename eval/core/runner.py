"""逐题执行一次实验：调 /search，记录每个候选块及其等级。"""

import time
import uuid
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.session import SessionLocal
from app.main import app
from app.models.document import Document
from eval.core.metrics import compute_case_metrics, grade_hit
from eval.core.models import EvalDataset, ExperimentConfig

HEADERS = {"X-API-Key": "rk_dev_demo_key"}


async def document_titles(kb_id: str) -> dict[uuid.UUID, str]:
    async with SessionLocal() as db:
        rows = await db.execute(
            select(Document.document_id, Document.title).where(Document.kb_id == uuid.UUID(kb_id))
        )
        return {document_id: title for document_id, title in rows}


async def run_experiment(dataset: EvalDataset, config: ExperimentConfig) -> list[dict[str, Any]]:
    titles = await document_titles(dataset.kb_id)
    rows: list[dict[str, Any]] = []
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://eval", timeout=300) as client:
        for case in dataset.cases:
            started = time.perf_counter()
            payload = {
                "query": case.question,
                "kb_ids": [dataset.kb_id],
                "top_k": config.top_k,
                "mode": config.mode,
                "include_context": config.include_context,
                "rerank": config.rerank,
            }
            try:
                response = await client.post("/api/v1/search", headers=HEADERS, json=payload)
                response.raise_for_status()
                hits = response.json()["hits"]
                error = None
            except Exception as exc:  # noqa: BLE001 - 评测要把异常记成数据
                hits, error = [], f"{type(exc).__name__}: {exc}"

            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            contexts = []
            for hit in hits:
                title = titles.get(uuid.UUID(hit["document_id"]), "")
                contexts.append(
                    {
                        "chunk_id": hit["chunk_id"],
                        "document_id": hit["document_id"],
                        "title": title,
                        "header_path": hit.get("header_path") or "",
                        "content": hit.get("content") or "",
                        "role": hit.get("role"),
                        "score": hit.get("score"),
                        "rerank_score": hit.get("rerank_score"),
                        "grade": grade_hit(case, title, hit.get("header_path") or ""),
                    }
                )

            # 评测只认 role=hit 的块；上下文块是补充材料，不参与排名
            hit_contexts = [item for item in contexts if item["role"] == "hit"]
            metrics = compute_case_metrics(case, hit_contexts, config.top_k)
            rows.append(
                {
                    "case_id": case.id,
                    "question": case.question,
                    "expected_documents": case.expected_documents,
                    "expected_headings": case.expected_headings,
                    "error": error,
                    "latency_ms": latency_ms,
                    "contexts": contexts,
                    "top_ids": [item["chunk_id"] for item in hit_contexts],
                    **metrics,
                }
            )
    return rows
