"""
The migration that makes a task's assignee required (#350, ADR-0015), run
against a database of its own — the suite's is already at head.
"""

import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.db import engine

BEFORE = "366dff4941fb"
AFTER = "b5e1f7c3a920"
ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"


@pytest.fixture
def connection() -> Generator[Connection]:
    database = f"{engine.url.database}_assignee_migration"
    admin = create_engine(
        engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))
        conn.execute(text(f'CREATE DATABASE "{database}"'))
    scratch = create_engine(engine.url.set(database=database))
    try:
        with scratch.connect() as conn:
            yield conn
    finally:
        scratch.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))
        admin.dispose()


def _migrate(connection: Connection, direction: str, revision: str) -> None:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_INI.parent / "app/alembic"))
    config.attributes["connection"] = connection
    getattr(command, direction)(config, revision)
    connection.commit()


def _assignees(connection: Connection) -> dict[str, tuple[uuid.UUID | None, ...]]:
    rows = connection.execute(
        text("SELECT title, assignee_id, assignee_bot_user_id FROM task")
    ).all()
    return {row.title: (row.assignee_id, row.assignee_bot_user_id) for row in rows}


def _activity_count(connection: Connection) -> int:
    count: int = connection.execute(
        text("SELECT count(*) FROM activityentry")
    ).scalar_one()
    return count


def _insert_task(
    connection: Connection,
    *,
    title: str,
    owner: uuid.UUID,
    project: uuid.UUID,
    assignee: uuid.UUID | None = None,
    bot: uuid.UUID | None = None,
    deletion: uuid.UUID | None = None,
) -> None:
    connection.execute(
        text(
            "INSERT INTO task (id, title, status, owner_id, project_id, reporter_id, "
            "assignee_id, assignee_bot_user_id, deletion_id) "
            "VALUES (:id, :title, 'todo', :owner, :project, :owner, :assignee, "
            ":bot, :deletion)"
        ),
        {
            "id": uuid.uuid4(),
            "title": title,
            "owner": owner,
            "project": project,
            "assignee": assignee,
            "bot": bot,
            "deletion": deletion,
        },
    )


def _seed(connection: Connection) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """
    An owner with a project and a bot user, and tasks predating the change:
    two with nobody on them (one soft-deleted), one on the owner, one on the
    bot user.
    """
    user_id, project_id, bot_id, deletion_id = (uuid.uuid4() for _ in range(4))
    connection.execute(
        text(
            'INSERT INTO "user" (id, email, is_active, is_superuser, session_version) '
            "VALUES (:id, 'assignee@example.com', true, false, 0)"
        ),
        {"id": user_id},
    )
    connection.execute(
        text(
            "INSERT INTO project (id, name, is_inbox, is_archived, owner_id) "
            "VALUES (:id, 'Inbox', true, false, :owner)"
        ),
        {"id": project_id, "owner": user_id},
    )
    connection.execute(
        text(
            "INSERT INTO botuser (id, name, owner_id, create_tasks, read_tasks, "
            "update_tasks, delete_tasks, add_comments, create_tags, read_activity) "
            "VALUES (:id, 'Agent', :owner, true, true, true, true, true, true, false)"
        ),
        {"id": bot_id, "owner": user_id},
    )
    connection.execute(
        text("INSERT INTO deletion (id, owner_id) VALUES (:id, :owner)"),
        {"id": deletion_id, "owner": user_id},
    )
    common = {"owner": user_id, "project": project_id}
    _insert_task(connection, title="nobody's", **common)
    _insert_task(connection, title="nobody's, deleted", deletion=deletion_id, **common)
    _insert_task(connection, title="the owner's", assignee=user_id, **common)
    _insert_task(connection, title="the bot's", bot=bot_id, **common)
    connection.commit()
    return user_id, project_id, bot_id


def test_round_trip(connection: Connection) -> None:
    _migrate(connection, "upgrade", BEFORE)
    user_id, _, bot_id = _seed(connection)
    activity_before = _activity_count(connection)

    _migrate(connection, "upgrade", AFTER)

    # Every task with nobody on it is the owner's now, deleted ones too; the
    # rest are where they were, and the log has not grown.
    after = {
        "nobody's": (user_id, None),
        "nobody's, deleted": (user_id, None),
        "the owner's": (user_id, None),
        "the bot's": (None, bot_id),
    }
    assert _assignees(connection) == after
    assert _activity_count(connection) == activity_before

    # The data change is not undone: the downgrade only loosens the rules.
    _migrate(connection, "downgrade", BEFORE)
    assert _assignees(connection) == after
    connection.execute(
        text("UPDATE task SET assignee_id = NULL WHERE title = 'nobody''s'")
    )
    connection.commit()

    _migrate(connection, "upgrade", AFTER)
    assert _assignees(connection) == after


def test_a_task_has_exactly_one_assignee(connection: Connection) -> None:
    _migrate(connection, "upgrade", BEFORE)
    user_id, project_id, bot_id = _seed(connection)
    _migrate(connection, "upgrade", AFTER)
    common = {"owner": user_id, "project": project_id}

    with pytest.raises(IntegrityError):
        _insert_task(connection, title="nobody's", **common)
    connection.rollback()

    with pytest.raises(IntegrityError):
        _insert_task(connection, title="both", assignee=user_id, bot=bot_id, **common)
    connection.rollback()


def test_deleting_the_owner_still_takes_their_tasks(connection: Connection) -> None:
    """
    The assignee keys are no longer `SET NULL`: a null landing before the
    `owner_id` cascade would fail the new check and refuse the deletion.
    """
    _migrate(connection, "upgrade", BEFORE)
    user_id, _, _ = _seed(connection)
    _migrate(connection, "upgrade", AFTER)

    connection.execute(text('DELETE FROM "user" WHERE id = :id'), {"id": user_id})
    connection.commit()

    assert _assignees(connection) == {}
