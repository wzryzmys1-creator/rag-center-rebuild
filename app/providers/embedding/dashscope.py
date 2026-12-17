import httpx

from app.core.config import settings

_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """把一批文本转成向量。返回的列表与入参等长、同序。"""
    if not texts:
        return []

    vectors: list[list[float]] = []
    batch_size = settings.embedding_batch_size

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            resp = await client.post(
                f"{settings.model_base_url}/embeddings",
                headers={"Authorization": f"Bearer {settings.model_api_key}"},
                json={"model": settings.embedding_model, "input": batch},
            )
            resp.raise_for_status()

            # 接口不保证返回顺序，按 index 归位，否则向量会和别的文本对错
            data = sorted(resp.json()["data"], key=lambda item: item["index"])
            for item in data:
                vector = item["embedding"]
                if len(vector) != settings.embedding_dimensions:
                    raise ValueError(
                        f"模型返回 {len(vector)} 维，与配置的 {settings.embedding_dimensions} 维不一致"
                    )
                vectors.append(vector)

    return vectors
