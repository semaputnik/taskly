"""Every task has an assignee

Revision ID: b5e1f7c3a920
Revises: 366dff4941fb
Create Date: 2026-12-01 00:00:00.000000

A task's assignee becomes required (#350, ADR-0015): the owner unless one of
the owner's bot users has it.

Every task with no assignee is put on its owner, soft-deleted tasks included,
so restoring one never brings an unassigned task back. No activity entry is
written for it: nobody changed the work, the product stopped having a word
for "nobody".

The check that allowed at most one of the two assignee columns becomes one
that requires exactly one. With it, neither foreign key can stay `ON DELETE
SET NULL`: a cleared column would fail the check, and deleting a user already
fails that way when the null lands before the task's own `owner_id` cascade
removes the row. Both keys become plain references, the way the reporter's
already are (f4b2a9e17c30). Nothing hard-deletes a bot user except its
owner's deletion, which takes the owner's tasks with it in the same
statement.

The data change cannot be undone: once every task has an assignee there is
no telling which ones had none. `downgrade()` restores the old constraint and
the old `SET NULL` keys and leaves every task on whoever it is on now.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b5e1f7c3a920"
down_revision = "366dff4941fb"
branch_labels = None
depends_on = None

CONSTRAINT = "task_one_assignee"
USER_KEY = "task_assignee_id_fkey"
BOT_USER_KEY = "task_assignee_bot_user_id_fkey"


def _assignee_keys(ondelete: str | None) -> None:
    op.drop_constraint(USER_KEY, "task", type_="foreignkey")
    op.drop_constraint(BOT_USER_KEY, "task", type_="foreignkey")
    op.create_foreign_key(
        USER_KEY, "task", "user", ["assignee_id"], ["id"], ondelete=ondelete
    )
    op.create_foreign_key(
        BOT_USER_KEY,
        "task",
        "botuser",
        ["assignee_bot_user_id"],
        ["id"],
        ondelete=ondelete,
    )


def upgrade() -> None:
    _assignee_keys(None)
    op.execute(
        "UPDATE task SET assignee_id = owner_id "
        "WHERE assignee_id IS NULL AND assignee_bot_user_id IS NULL"
    )
    op.drop_constraint(CONSTRAINT, "task", type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        "task",
        "(assignee_id IS NULL) <> (assignee_bot_user_id IS NULL)",
    )


def downgrade() -> None:
    # The constraint and the keys only: which tasks had no assignee before
    # the upgrade is not recorded anywhere, so they stay on their owner.
    op.drop_constraint(CONSTRAINT, "task", type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        "task",
        "assignee_id IS NULL OR assignee_bot_user_id IS NULL",
    )
    _assignee_keys("SET NULL")
