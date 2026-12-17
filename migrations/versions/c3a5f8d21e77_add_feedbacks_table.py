"""add feedbacks table

前端（照搬原项目）的检索调试台有「给这次检索打分」功能，落地一张表。

Revision ID: c3a5f8d21e77
Revises: 9f1c2b7d4e50
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c3a5f8d21e77"
down_revision = "9f1c2b7d4e50"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedbacks",
        sa.Column("feedback_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("log_id", sa.String(length=64), nullable=True),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_feedbacks_tenant_id", "feedbacks", ["tenant_id"])
    op.create_index("ix_feedbacks_trace_id", "feedbacks", ["trace_id"])


def downgrade() -> None:
    op.drop_index("ix_feedbacks_trace_id", table_name="feedbacks")
    op.drop_index("ix_feedbacks_tenant_id", table_name="feedbacks")
    op.drop_table("feedbacks")
