"""索引任务：worker 里重放"建行之后的那些活"。"""

import asyncio
import logging
import selectors
import uuid

import httpx

from app.celery_app import celery_app
from app.db.session import SessionLocal, engine
from app.repositories.document_repository import DocumentRepository
from app.services.document_service import DocumentService

logger = logging.getLogger(__name__)

# 只有"外部服务抖动"类错误值得重试；切块为空、文档不存在这类重试也没用
RETRYABLE_ERRORS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.NetworkError,
    ConnectionError,
    TimeoutError,
)


def _run(coro) -> None:
    """Windows 上默认的 Proactor 事件循环跟 psycopg 异步不兼容，统一换 Selector。"""
    asyncio.run(coro, loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))


async def _index(document_id: uuid.UUID) -> None:
    try:
        async with SessionLocal() as db:
            # mark_failed=False：状态由任务决定 —— 要重试时不能先把文档标成失败
            await DocumentService(db).index_document(document_id, mark_failed=False)
    finally:
        # 每个任务都 asyncio.run 建了新事件循环，旧连接池里的连接绑在上一个循环上，
        # 不释放会在第二次任务时炸 "attached to a different loop"
        await engine.dispose()


async def _mark_failed(document_id: uuid.UUID, message: str) -> None:
    try:
        async with SessionLocal() as db:
            await DocumentRepository(db).mark_failed(document_id, message)
    finally:
        await engine.dispose()


@celery_app.task(bind=True, max_retries=2, default_retry_delay=5)
def index_document_task(self, document_id: str) -> None:
    """文档索引任务。

    状态机：
        处理中(0) --成功--> 完成(1)
        - 可重试错误（超时/连不上）：保持 0，等下一次重试
        - 不可重试错误 / 重试用尽：改成失败(2)，并写 error_message
    """
    doc_id = uuid.UUID(document_id)
    try:
        _run(_index(doc_id))
        logger.info("索引成功 | document_id=%s", document_id)
    except Exception as exc:
        if isinstance(exc, RETRYABLE_ERRORS) and self.request.retries < self.max_retries:
            logger.warning(
                "索引失败，准备重试 | document_id=%s | retry=%s/%s | error=%s",
                document_id,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            # 重试期间状态仍是 0（处理中），客户端轮询能看到"还在跑"
            raise self.retry(exc=exc)

        # 区分两种情况：错误本身不值得重试，还是重试次数用完了
        message = (
            f"索引失败（已重试 {self.request.retries} 次）：{exc}"
            if isinstance(exc, RETRYABLE_ERRORS)
            else f"索引失败：{exc}"
        )
        _run(_mark_failed(doc_id, message))
        logger.error("索引终止 | document_id=%s | %s", document_id, message)
        raise
