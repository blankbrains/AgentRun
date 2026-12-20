"""memory governance: TTL columns + audit table

Revision ID: 0002_memory_governance
Revises: 0001_baseline
Create Date: 2026-12-20
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "0002_memory_governance"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE memories ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE memories ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE")
    op.create_table(
        "memory_audit",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("memory_id", UUID(as_uuid=True), nullable=True),
        sa.Column("project_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("scope", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("detail", sa.dialects.postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_memory_audit_memory_id", "memory_audit", ["memory_id"], if_not_exists=True)
    op.create_index("ix_memory_audit_project_id", "memory_audit", ["project_id"], if_not_exists=True)
    op.create_index("ix_memory_audit_action", "memory_audit", ["action"], if_not_exists=True)
    op.create_index("ix_memory_audit_created_at", "memory_audit", ["created_at"], if_not_exists=True)
    op.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'")


def downgrade() -> None:
    op.drop_table("memory_audit", if_exists=True)
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS expires_at")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS updated_at")
