from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_api_key
from app.db.session import get_db
from app.models.tenant import ApiKey, Tenant

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "X-API-Key"}


def _from_bearer(authorization: str | None) -> str | None:
    """前端（照搬原项目）发的是 Authorization: Bearer <key>，这里兼容一下。"""
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


async def get_current_tenant(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> Tenant:
    """凭证 → 租户。身份由数据库说了算，不由客户端声明。"""
    raw_key = x_api_key or _from_bearer(authorization)
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少 API Key",
            headers=_UNAUTHORIZED_HEADERS,
        )

    result = await db.execute(
        select(Tenant)
        .join(ApiKey, ApiKey.tenant_id == Tenant.tenant_id)
        .where(
            ApiKey.key_hash == hash_api_key(raw_key),
            ApiKey.revoked_at.is_(None),
        )
    )
    tenant = result.scalar_one_or_none()

    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效或已撤销的 API Key",
            headers=_UNAUTHORIZED_HEADERS,
        )
    return tenant
