"""demo mode: demo jobs and demo candidates

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs", sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "candidates", sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("candidates", "demo")
    op.drop_column("jobs", "demo")
