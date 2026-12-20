"""baseline schema (tables + additive columns)

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-20
"""
from __future__ import annotations

from alembic import op

from agentrun.models import Base

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

# Columns added after the first deployment; created here for fresh databases and
# guarded with IF NOT EXISTS so the migration is safe on existing ones.
_ADDITIVE_COLUMNS = (
    "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS actor VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
    "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS risk VARCHAR(16) NOT NULL DEFAULT 'medium'",
    "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS actor_role VARCHAR(32) NOT NULL DEFAULT ''",
    "ALTER TABLE runs ADD COLUMN IF NOT EXISTS created_by VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
    "ALTER TABLE runs ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
    "ALTER TABLE custom_tasks ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
    "ALTER TABLE memories ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
    "ALTER TABLE experiments ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
    "ALTER TABLE runs ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
)


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    for sql in _ADDITIVE_COLUMNS:
        op.execute(sql)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind, checkfirst=True)
