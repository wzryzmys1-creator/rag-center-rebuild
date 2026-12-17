from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.compat import (
    auth_router as compat_auth_router,
    documents_router as compat_documents_router,
    kb_router as compat_kb_router,
    rag_router as compat_rag_router,
)
from app.api.v1.routes.documents import reindex_router
from app.api.v1.routes.documents import router as documents_router
from app.api.v1.routes.knowledge_bases import router as knowledge_bases_router
from app.api.v1.routes.search import router as search_router
from app.core.config import settings
from app.db.redis import close_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # 退出时释放 Redis 连接池
    await close_redis()


app = FastAPI(title="RAG 能力中心（重写版）", version="0.1.0", lifespan=lifespan)

app.include_router(knowledge_bases_router)
app.include_router(documents_router)
app.include_router(reindex_router)
app.include_router(search_router)
# 前端兼容层（照搬原项目前端的契约）
app.include_router(compat_auth_router)
app.include_router(compat_kb_router)
app.include_router(compat_documents_router)
app.include_router(compat_rag_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "env": settings.app_env}


# ---------------------------------------------------------------------------
# 生产部署：前端构建产物（frontend/dist）由 FastAPI 直接托管，
# 单进程一个端口就能访问页面 + 接口，不需要额外 Nginx。
# 路由顺序很关键：先注册业务路由，最后注册静态与 SPA 兜底，避免把 /api 遮住。
# ---------------------------------------------------------------------------
_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"

if _DIST.is_dir():
    _assets = _DIST / "assets"
    if _assets.is_dir():
        app.mount("/assets", StaticFiles(directory=_assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        """静态文件存在就返回文件；否则交给前端路由（刷新 /retrieve 不会 404）。"""
        candidate = _DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")
