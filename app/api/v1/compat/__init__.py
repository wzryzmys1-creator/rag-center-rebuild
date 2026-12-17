"""前端兼容层：让照搬过来的原项目前端能直接用。"""

from app.api.v1.compat.routes_auth import router as auth_router
from app.api.v1.compat.routes_documents import router as documents_router
from app.api.v1.compat.routes_kb import router as kb_router
from app.api.v1.compat.routes_rag import router as rag_router

__all__ = ["auth_router", "documents_router", "kb_router", "rag_router"]
