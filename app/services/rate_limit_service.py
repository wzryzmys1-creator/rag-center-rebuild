"""限流：QPS（按秒计数）+ 日检索量（按天计数），都放 Redis。

照原项目 app/services/rate_limit_service.py 的做法：
    QPS  key = rag:ratelimit:retrieve:{tenant}:{秒}      INCR 后 > 上限就拒绝，2 秒自动过期
    日量  key = rag:quota:retrieve:daily:{tenant}:{日期}  检索成功后再 INCR，过期到当天结束

两个东西不放在 Postgres 的原因：
    1. 每秒都要改同一行 → 行锁排队，限流器自己变成瓶颈
    2. 秒级计数器第二天就没用了 → 需要定时清理，Redis 天然支持过期

顺序上"先检查、后记录"：
    检查用 QPS + 昨天的日量，避免失败请求把配额吃掉；
    只有真正返回了结果，才给日量 +1。
"""

import logging
from datetime import UTC, datetime, timedelta
from time import time

from fastapi import HTTPException, status
from redis.asyncio import Redis

from app.db.redis import get_redis

logger = logging.getLogger(__name__)

_QPS_KEY_TTL = 2
_RETRY_AFTER_HEADERS = {"Retry-After": "1"}


class RateLimitService:
    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis if redis is not None else get_redis()

    async def check_retrieve(self, tenant_id: str, *, qps_limit: int, daily_limit: int) -> None:
        """检索前调用：先看这一秒是不是打太快，再看今天是不是用完了。"""
        await self._check_qps(tenant_id, qps_limit)
        await self._check_daily_quota(tenant_id, daily_limit)

    async def record_retrieve_success(self, tenant_id: str) -> None:
        """检索成功后调用：日检索量 +1（同时续期，防止 key 半夜消失）。"""
        key = _daily_retrieve_key(tenant_id)
        pipe = self.redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, _seconds_until_end_of_utc_day() + 3600)
        await pipe.execute()

    async def get_daily_retrieve_count(self, tenant_id: str) -> int:
        return int(await self.redis.get(_daily_retrieve_key(tenant_id)) or 0)

    async def _check_qps(self, tenant_id: str, qps_limit: int) -> None:
        second = int(time())
        key = f"rag:ratelimit:retrieve:{tenant_id}:{second}"
        count = int(await self.redis.incr(key))
        # 只在第一次（count == 1）设过期，之后每次 INCR 不重置，
        # 否则持续打请求会让这个 key 永远不过期
        if count == 1:
            await self.redis.expire(key, _QPS_KEY_TTL)
        if count > qps_limit:
            logger.warning(
                "QPS 超限 | tenant=%s | second=%s | count=%s | limit=%s",
                tenant_id,
                second,
                count,
                qps_limit,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"检索请求过于频繁（上限 {qps_limit} QPS），请稍后再试",
                headers=_RETRY_AFTER_HEADERS,
            )

    async def _check_daily_quota(self, tenant_id: str, daily_limit: int) -> None:
        count = await self.get_daily_retrieve_count(tenant_id)
        if count >= daily_limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"日检索量已达上限（{daily_limit} 次）",
            )


def _daily_retrieve_key(tenant_id: str) -> str:
    day = datetime.now(UTC).strftime("%Y%m%d")
    return f"rag:quota:retrieve:daily:{tenant_id}:{day}"


def _seconds_until_end_of_utc_day() -> int:
    now = datetime.now(UTC)
    end = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(int((end - now).total_seconds()), 1)
