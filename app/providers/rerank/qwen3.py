import httpx

from app.core.config import settings

# 给交叉编码器的排序指令：它决定了“什么算更相关”
INSTRUCT = (
    "根据用户问题对候选片段做严格相关性排序。"
    "优先保留能直接回答问题、给出明确规则、数值、条件或结论的片段；"
    "仅主题相似、只提供背景、需要推测才能关联的片段应降低排名。"
)


class RerankError(Exception):
    """精排失败：调用方应当降级为召回顺序，而不是让整个检索失败。"""


async def rerank(
    query: str, documents: list[str], top_n: int
) -> list[tuple[int, float]]:
    """返回 [(候选下标, relevance_score)]，已按分数从高到低排好。"""
    if not documents:
        return []
    if not settings.rerank_base_url:
        raise RerankError("未配置 RERANK_BASE_URL")

    payload = {
        "model": settings.rerank_model,
        "query": query,
        "documents": documents,
        "top_n": min(top_n, len(documents)),
        "instruct": INSTRUCT,
    }

    try:
        async with httpx.AsyncClient(timeout=settings.rerank_timeout_seconds) as client:
            response = await client.post(
                f"{settings.rerank_base_url.rstrip('/')}/reranks",
                headers={
                    "Authorization": f"Bearer {settings.rerank_api_key or settings.model_api_key}"
                },
                json=payload,
            )
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise RerankError("精排请求超时") from exc
    except httpx.HTTPError as exc:
        raise RerankError(f"精排请求失败：{type(exc).__name__}") from exc

    results = response.json().get("results") or []
    if not results:
        raise RerankError("精排返回结果为空")

    ranked = sorted(results, key=lambda item: item["relevance_score"], reverse=True)
    return [(int(item["index"]), float(item["relevance_score"])) for item in ranked]
