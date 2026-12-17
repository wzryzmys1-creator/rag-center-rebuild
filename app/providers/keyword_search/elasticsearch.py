import logging
import uuid

import httpx

from app.core.config import settings
from app.models.chunk import Chunk

logger = logging.getLogger(__name__)

INDEX = settings.elasticsearch_index

# 建索引时用 ik_max_word（细粒度，尽量多切），查询时用 ik_smart（粗粒度，少噪声）
INDEX_BODY = {
    "mappings": {
        "properties": {
            "chunk_id": {"type": "keyword"},
            "tenant_id": {"type": "keyword"},
            "kb_id": {"type": "keyword"},
            "document_id": {"type": "keyword"},
            "chunk_index": {"type": "integer"},
            "header_path": {
                "type": "text",
                "analyzer": "ik_max_word",
                "search_analyzer": "ik_smart",
            },
            "content": {
                "type": "text",
                "analyzer": "ik_max_word",
                "search_analyzer": "ik_smart",
            },
        }
    }
}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.elasticsearch_url, timeout=30.0)


async def ensure_index() -> None:
    async with _client() as client:
        resp = await client.put(f"/{INDEX}", json=INDEX_BODY)
        if resp.status_code not in (200, 400):
            resp.raise_for_status()
        if resp.status_code == 400 and "resource_already_exists_exception" not in resp.text:
            resp.raise_for_status()


async def delete_document_chunks(document_id: uuid.UUID) -> None:
    async with _client() as client:
        resp = await client.post(
            f"/{INDEX}/_delete_by_query",
            json={"query": {"term": {"document_id": str(document_id)}}},
        )
        # 索引还不存在时忽略
        if resp.status_code not in (200, 404):
            resp.raise_for_status()


async def index_chunks(chunks: list[Chunk]) -> None:
    """把 chunk 写进 ES，_id 用 chunk_id 保证重复写是覆盖而不是新增。"""
    if not chunks:
        return

    lines: list[str] = []
    for chunk in chunks:
        lines.append('{"index":{"_id":"%s"}}' % chunk.chunk_id)
        lines.append(
            httpx._content.json_dumps(
                {
                    "chunk_id": str(chunk.chunk_id),
                    "tenant_id": chunk.tenant_id,
                    "kb_id": str(chunk.kb_id),
                    "document_id": str(chunk.document_id),
                    "chunk_index": chunk.chunk_index,
                    "header_path": chunk.header_path,
                    "content": chunk.content,
                },
                ensure_ascii=False,
            )
        )
    body = "\n".join(lines) + "\n"

    async with _client() as client:
        resp = await client.post(
            f"/{INDEX}/_bulk",
            content=body.encode("utf-8"),
            headers={"Content-Type": "application/x-ndjson"},
        )
        resp.raise_for_status()
        if resp.json().get("errors"):
            logger.warning("ES 批量写入存在失败项")


async def search_chunks(
    query: str, tenant_id: str, kb_ids: list[uuid.UUID], top_k: int
) -> list[tuple[uuid.UUID, float]]:
    body = {
        "size": top_k,
        "_source": ["chunk_id"],
        "query": {
            "bool": {
                # filter 不参与打分，还能走缓存：租户与知识库过滤都放这里
                "filter": [
                    {"term": {"tenant_id": tenant_id}},
                    {"terms": {"kb_id": [str(kb) for kb in kb_ids]}},
                ],
                "must": [{"match": {"content": query}}],
            }
        },
    }

    async with _client() as client:
        resp = await client.post(f"/{INDEX}/_search", json=body)
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        hits = resp.json()["hits"]["hits"]

    return [(uuid.UUID(hit["_id"]), float(hit["_score"])) for hit in hits]
