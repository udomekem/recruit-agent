"""screening calls: screen_calls and screen_turns

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "screen_calls",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("candidates.id"), nullable=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=14), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("step", sa.String(length=80), nullable=False, server_default="opening"),
        sa.Column("step_tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hostile_turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("flags", JSONB, nullable=False, server_default="[]"),
        sa.Column("captures", JSONB, nullable=False, server_default="{}"),
        sa.Column("candidate_questions", JSONB, nullable=False, server_default="[]"),
        sa.Column("preferred_time", sa.String(length=200), nullable=True),
        sa.Column("vapi_call_id", sa.String(length=100), nullable=True, unique=True),
        sa.Column("turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("model_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("latencies_ms", JSONB, nullable=False, server_default="[]"),
        sa.Column("prompt_id", sa.String(length=60), nullable=True),
        sa.Column("prompt_version", sa.String(length=20), nullable=True),
        sa.Column("model", sa.String(length=60), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.Text(), nullable=True),
        sa.Column("erased", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("candidate_id", "attempt", name="uq_screen_attempt"),
    )
    op.create_index("ix_screen_calls_candidate_id", "screen_calls", ["candidate_id"])
    op.create_index("ix_screen_calls_job_id", "screen_calls", ["job_id"])
    op.create_table(
        "screen_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "call_id",
            sa.Uuid(),
            sa.ForeignKey("screen_calls.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.String(length=10), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("step", sa.String(length=80), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=True),
        sa.Column("checks", JSONB, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("call_id", "position", name="uq_screen_turn"),
    )
    op.create_index("ix_screen_turns_call_id", "screen_turns", ["call_id"])
    op.add_column("outbound_emails", sa.Column("screen_call_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("outbound_emails", "screen_call_id")
    op.drop_table("screen_turns")
    op.drop_table("screen_calls")
