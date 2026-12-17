"""兼容层：/api/v1/auth/me。

前端用它拿套餐、功能开关、限额和当天用量，决定页面上哪些选项可点。
"""

from fastapi import APIRouter, Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _from_bearer, get_current_tenant
from app.api.v1.compat.response import ok
from app.api.v1.compat.serialize import auth_me
from app.core.security import hash_api_key
from app.db.session import get_db
from app.models.tenant import ApiKey, Tenant
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.services.rate_limit_service import RateLimitService
from app.tenant import plan_presets
from app.tenant.plan_resolver import PlanResolver

router = APIRouter(prefix="/api/v1/auth", tags=["compat"])


@router.get("/me")
async def me(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    raw_key = x_api_key or _from_bearer(authorization) or ""
    key_row = (
        await db.execute(
            select(ApiKey).where(ApiKey.key_hash == hash_api_key(raw_key))
        )
    ).scalar_one_or_none()

    plan = PlanResolver.resolve_plan(tenant)
    preset = plan_presets.PLAN_PRESETS[plan.plan]
    kb_count = await KnowledgeBaseRepository(db).count_by_tenant(tenant.tenant_id)
    daily = await RateLimitService().get_daily_retrieve_count(tenant.tenant_id)

    return ok(
        auth_me(
            tenant,
            plan,
            preset,
            key_prefix=key_row.key_prefix if key_row else None,
            key_name=key_row.name if key_row else None,
            kb_count=kb_count,
            retrieve_daily=daily,
        )
    )
