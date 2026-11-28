"""screen reports; decision stage and report

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "screen_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column(
            "call_id", sa.Uuid(), sa.ForeignKey("screen_calls.id"), nullable=False, unique=True
        ),
        sa.Column("score_id", sa.Uuid(), sa.ForeignKey("scores.id"), nullable=True),
        sa.Column("questions", JSONB, nullable=False),
        sa.Column("confirms", JSONB, nullable=False),
        sa.Column("communication", sa.Text(), nullable=False, server_default=""),
        sa.Column("red_flags", JSONB, nullable=False, server_default="[]"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("flags", JSONB, nullable=False, server_default="[]"),
        sa.Column("call_score", sa.Float(), nullable=True),
        sa.Column("cv_score", sa.Float(), nullable=False),
        sa.Column("total", sa.Float(), nullable=False),
        sa.Column("band", sa.String(length=10), nullable=False),
        sa.Column("reasons", JSONB, nullable=False),
        sa.Column("injection_suspected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("prompt_id", sa.String(length=60), nullable=True),
        sa.Column("prompt_version", sa.String(length=20), nullable=True),
        sa.Column("model", sa.String(length=60), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=True),
        sa.Column("erased", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_screen_reports_candidate_id", "screen_reports", ["candidate_id"])
    op.add_column(
        "decisions",
        sa.Column("stage", sa.String(length=10), nullable=False, server_default="cv"),
    )
    op.add_column("decisions", sa.Column("report_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("decisions", "report_id")
    op.drop_column("decisions", "stage")
    op.drop_table("screen_reports")
