"""Redis 异步客户端。

这里只放"高频、可丢、要自动过期"的东西（限流计数、日配额）。
真正的业务数据仍在 Postgres 里，Redis 挂了只是限流失效，不能影响检索本身。
"""

import redis.asyncio as aioredis

from app.core.config import settings

_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    """全局单例：连接池复用，避免每个请求都新建连接。"""
    global _client
    if _client is None:
        _client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
