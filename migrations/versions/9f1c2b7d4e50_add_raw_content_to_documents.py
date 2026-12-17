"""add raw_content to documents

原文落库：异步 worker 拿不到请求内存，重试和重建索引都要靠它重放。

Revision ID: 9f1c2b7d4e50
Revises: 497f979e1a07
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op

revision = "9f1c2b7d4e50"
down_revision = "497f979e1a07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 老行没有原文，用一个空串默认值兜住，保证 NOT NULL 能加上
    op.add_column(
        "documents",
        sa.Column("raw_content", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("documents", "raw_content")
