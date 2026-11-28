"""bookings, interview hours, call purpose

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "screen_calls",
        sa.Column("purpose", sa.String(length=10), nullable=False, server_default="screen"),
    )
    # one live attempt number per candidate and purpose (a booking call restarts at 1)
    op.drop_constraint("uq_screen_attempt", "screen_calls", type_="unique")
    op.create_unique_constraint(
        "uq_screen_attempt", "screen_calls", ["candidate_id", "purpose", "attempt"]
    )
    op.create_table(
        "interview_hours",
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), primary_key=True),
        sa.Column("weekly", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("timezone", sa.String(length=60), nullable=False),
        sa.Column("length_minutes", sa.Integer(), nullable=False, server_default="45"),
        sa.Column("interviewer_email", sa.String(length=320), nullable=False),
        sa.Column(
            "calendar_provider", sa.String(length=10), nullable=False, server_default="local"
        ),
        sa.Column("updated_by", sa.String(length=120), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "bookings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("screen_calls.id"), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("candidate_tz", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("ical_uid", sa.String(length=200), nullable=False, unique=True),
        sa.Column("provider", sa.String(length=10), nullable=False, server_default="local"),
        sa.Column("provider_event_id", sa.String(length=200), nullable=True),
        sa.Column("outbox_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("candidate_id", name="uq_booking_candidate"),
    )
    op.create_index("ix_bookings_job_id", "bookings", ["job_id"])
    op.create_index(
        "uq_booking_slot",
        "bookings",
        ["job_id", "starts_at"],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
    )


def downgrade() -> None:
    op.drop_table("bookings")
    op.drop_table("interview_hours")
    op.drop_constraint("uq_screen_attempt", "screen_calls", type_="unique")
    op.create_unique_constraint("uq_screen_attempt", "screen_calls", ["candidate_id", "attempt"])
    op.drop_column("screen_calls", "purpose")
