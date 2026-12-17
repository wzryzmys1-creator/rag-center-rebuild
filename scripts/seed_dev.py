"""本地造数据：一个演示租户 + 一把 API Key（可重复执行）。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\seed_dev.py

生产部署时用环境变量覆盖，别再用 demo key：
    SEED_TENANT_ID=tenant_prod SEED_API_KEY=你的随机key SEED_TENANT_NAME=生产租户 \
    SEED_PLAN=pro python scripts/seed_dev.py
"""

import asyncio
import os
import selectors

from sqlalchemy import select

from app.core.security import hash_api_key
from app.db.session import SessionLocal
from app.models.tenant import ApiKey, Tenant

TENANT_ID = os.getenv("SEED_TENANT_ID", "tenant_demo")
TENANT_NAME = os.getenv("SEED_TENANT_NAME", "演示租户")
PLAN = os.getenv("SEED_PLAN", "pro")
RAW_KEY = os.getenv("SEED_API_KEY", "rk_dev_demo_key")


async def seed() -> None:
    key_hash = hash_api_key(RAW_KEY)

    async with SessionLocal() as db:
        tenant = await db.get(Tenant, TENANT_ID)
        if tenant is None:
            db.add(Tenant(tenant_id=TENANT_ID, name=TENANT_NAME, plan=PLAN))
            print(f"已创建租户 {TENANT_ID}（{PLAN}）")

        exists = await db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
        if exists.scalar_one_or_none() is None:
            db.add(
                ApiKey(
                    tenant_id=TENANT_ID,
                    key_hash=key_hash,
                    key_prefix=RAW_KEY[:8],
                    name="dev key",
                )
            )
            print(f"已创建 API Key {RAW_KEY}")

        await db.commit()

    print("完成。")


def main() -> None:
    # 同样是 Windows 的 Proactor 问题，这里也要 SelectorEventLoop
    asyncio.run(
        seed(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    )


if __name__ == "__main__":
    main()
