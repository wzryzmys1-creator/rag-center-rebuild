"""Celery 应用：broker 和结果都放 Redis，与限流（db0）分库互不干扰。

启动 worker（Windows 必须 --pool=solo，见 app/tasks/indexing.py 顶部说明）：
    .\\.venv\\Scripts\\celery.exe -A app.celery_app worker --pool=solo -l info
"""

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "rag_center_rebuild",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_track_started=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # worker 启动时自动加载任务模块，否则任务没注册
    imports=["app.tasks.indexing"],
    broker_connection_retry_on_startup=True,
)
