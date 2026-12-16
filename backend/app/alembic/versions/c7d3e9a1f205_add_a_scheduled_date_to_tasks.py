"""Add a scheduled date to tasks

Revision ID: c7d3e9a1f205
Revises: b5e1f7c3a920
Create Date: 2026-12-15 00:00:00.000000

A task gains a scheduled date beside its due date (#367, ADR-0017): the day it
is planned to be worked on, date only, null when the task is not planned.

Only the column is added. No existing due date is copied into it and no row
changes: every task starts unplanned, and the owner schedules by hand.
`downgrade()` drops the column, and the plans in it with it.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c7d3e9a1f205"
down_revision = "b5e1f7c3a920"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("scheduled_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "scheduled_date")
