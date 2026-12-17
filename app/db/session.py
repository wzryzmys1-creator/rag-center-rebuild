from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

# psycopg3 同一个驱动既能同步（alembic）也能异步（服务），所以 URL 不用改
engine = create_async_engine(
    settings.database_url,
    pool_size=10,        # 常驻连接数
    max_overflow=20,     # 高峰期最多再临时开 20 个
    pool_pre_ping=True,  # 取连接前先探活，避免拿到已被服务端断开的死连接
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：每个请求一个 session，请求结束自动关闭归还连接。"""
    async with SessionLocal() as session:
        yield session
