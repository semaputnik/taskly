"""
The scheduled-date migration, run against a database of its own (#367).

The suite's database is already at head and full of other tests' rows, so the
round trip happens in a scratch database next to it, created and dropped here.
"""

import uuid
from collections.abc import Generator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text

from app.core.db import engine

BEFORE = "b5e1f7c3a920"
AFTER = "c7d3e9a1f205"
ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"


@pytest.fixture
def connection() -> Generator[Connection]:
    database = f"{engine.url.database}_scheduled_date_migration"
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


def _columns(connection: Connection) -> set[str]:
    rows = connection.execute(
        text(
            "SELECT column_name FROM information_schema.columns WHERE table_name='task'"
        )
    ).all()
    return {row.column_name for row in rows}


def _seed(connection: Connection) -> None:
    """An owner with a project and two tasks, one with a due date, one without."""
    user_id, project_id = uuid.uuid4(), uuid.uuid4()
    connection.execute(
        text(
            'INSERT INTO "user" (id, email, is_active, is_superuser, session_version) '
            "VALUES (:id, 'scheduled@example.com', true, false, 0)"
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
    for title, due in (("due Friday", date(2026, 12, 18)), ("no date", None)):
        connection.execute(
            text(
                "INSERT INTO task (id, title, status, owner_id, project_id, "
                "reporter_id, assignee_id, due_date) "
                "VALUES (:id, :title, 'todo', :owner, :project, :owner, :owner, :due)"
            ),
            {
                "id": uuid.uuid4(),
                "title": title,
                "owner": user_id,
                "project": project_id,
                "due": due,
            },
        )
    connection.commit()


def _dates(connection: Connection) -> dict[str, tuple[date | None, date | None]]:
    rows = connection.execute(
        text("SELECT title, due_date, scheduled_date FROM task")
    ).all()
    return {row.title: (row.due_date, row.scheduled_date) for row in rows}


def test_round_trip(connection: Connection) -> None:
    _migrate(connection, "upgrade", BEFORE)
    _seed(connection)

    _migrate(connection, "upgrade", AFTER)

    # Nothing is migrated: every task starts unplanned and keeps its deadline
    # (ADR-0017).
    assert _dates(connection) == {
        "due Friday": (date(2026, 12, 18), None),
        "no date": (None, None),
    }

    _migrate(connection, "downgrade", BEFORE)
    assert "scheduled_date" not in _columns(connection)

    _migrate(connection, "upgrade", AFTER)
    assert _dates(connection) == {
        "due Friday": (date(2026, 12, 18), None),
        "no date": (None, None),
    }
