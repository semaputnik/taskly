"""
Rows the readers cannot fully make sense of (#334), written straight into
the table rather than produced by today's writer, which never produces them:
a test that only reads what the writer writes cannot see this class of bug
(#299's near-miss).

Two kinds of awkward row:

- `details` that match no declared shape for any of the five entity types.
  `entity_type` and `entity_id` are columns, reliable exactly when the
  details are not, so a project entry still reads as a project and a tag as
  a tag. A comment or attachment entry names its task only inside the
  details that failed to decode, so it gets no subject reference at all
  rather than a guessed one (the web UI's `entryWords.ts` drops it too).
- An entry whose acting bot user the lookup cannot resolve. The foreign key
  makes a truly orphaned row impossible to insert, so the lookup is stubbed
  to miss instead. The entry records no name of its own, so the actor reads
  as "a deleted bot user", and no page fails.

Both `GET /activity-log/` and the MCP tools must answer over them.
"""

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import crud
from app.core.config import settings
from app.mcp.conventions import short_id
from app.mcp.tools.list_completions import list_completions_body
from app.mcp.tools.search_activity import search_activity_body
from app.models import ActivityAction, ActivityEntityType, ActivityEntry, ActivityOrder
from tests.utils.accounts import (
    ALL_PERMISSIONS,
    create_bot_user,
    create_project,
    create_task_record,
    create_user_headers,
    my_id,
)
from tests.utils.mcp import bot_headers
from tests.utils.mcp_body import caller_for

API = settings.API_V1_STR


def _insert(
    db: Session,
    owner_id: uuid.UUID,
    *,
    action: str,
    entity_type: ActivityEntityType,
    entity_id: uuid.UUID,
    details: dict[str, Any],
    actor_bot_user_id: uuid.UUID | None = None,
) -> None:
    db.add(
        ActivityEntry(
            owner_id=owner_id,
            actor_id=None if actor_bot_user_id else owner_id,
            actor_bot_user_id=actor_bot_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )
    )


def test_undecodable_entries_keep_their_own_kind_in_both_readers(
    client: TestClient, db: Session
) -> None:
    owner = create_user_headers(client, db)
    owner_id = uuid.UUID(my_id(client, owner))
    project_id = uuid.UUID(create_project(client, owner, "Errands"))
    task_id = uuid.UUID(
        create_task_record(client, owner, "Call the bank", project_id=str(project_id))[
            "id"
        ]
    )
    headers = bot_headers(
        client, owner, project_ids=[str(project_id)], permissions=ALL_PERMISSIONS
    )
    caller = caller_for(db, headers)
    tag_id, comment_id, attachment_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    # Each `details` misses a field its action requires. The comment and
    # attachment rows still name their task, so a bot user scoped to its
    # project still sees them (the scope reads `details.task.id`).
    task_ref = {"task": {"id": str(task_id), "title": "Call the bank"}}
    rows = [
        (ActivityAction.TASK_COMPLETED, ActivityEntityType.TASK, task_id, {}),
        (ActivityAction.PROJECT_CREATED, ActivityEntityType.PROJECT, project_id, {}),
        (ActivityAction.TAG_CREATED, ActivityEntityType.TAG, tag_id, {}),
        (
            ActivityAction.COMMENT_ADDED,
            ActivityEntityType.COMMENT,
            comment_id,
            task_ref,
        ),
        (
            ActivityAction.ATTACHMENT_ADDED,
            ActivityEntityType.ATTACHMENT,
            attachment_id,
            task_ref,
        ),
    ]
    for action, entity_type, entity_id, details in rows:
        _insert(
            db,
            owner_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )
    db.commit()

    r = client.get(f"{API}/activity-log/", headers=owner, params={"limit": 100})
    assert r.status_code == 200, r.text
    unreadable = {
        entry["entity_id"]: entry["entity_type"]
        for entry in r.json()["data"]
        if entry["details"]["kind"] == "unrecognized"
    }
    assert unreadable == {
        str(task_id): "task",
        str(project_id): "project",
        str(tag_id): "tag",
        str(comment_id): "comment",
        str(attachment_id): "attachment",
    }

    result = search_activity_body(db, caller, order=ActivityOrder.OLDEST, limit=200)
    subjects = [
        row["subject"]
        for row in result["entries"]
        if row["what"] == "Something changed"
    ]
    assert subjects == [
        {"type": "task", "id": short_id(task_id), "title": "Untitled task"},
        {"type": "project", "id": str(project_id), "name": "Untitled project"},
        {"type": "tag", "id": str(tag_id), "name": "Untitled tag"},
        None,
        None,
    ]


def test_an_unresolvable_bot_actor_reads_as_a_deleted_bot_user(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = create_user_headers(client, db)
    owner_id = uuid.UUID(my_id(client, owner))
    project_id = create_project(client, owner, "Errands")
    task = create_task_record(client, owner, "Call the bank", project_id=project_id)
    actor = create_bot_user(
        client,
        owner,
        project_ids=[project_id],
        permissions=ALL_PERMISSIONS,
        name="Closer",
    )
    headers = bot_headers(
        client, owner, project_ids=[project_id], permissions=ALL_PERMISSIONS
    )
    caller = caller_for(db, headers)
    _insert(
        db,
        owner_id,
        action=ActivityAction.TASK_COMPLETED,
        entity_type=ActivityEntityType.TASK,
        entity_id=uuid.UUID(task["id"]),
        details={"title": "Call the bank"},
        actor_bot_user_id=uuid.UUID(actor["id"]),
    )
    db.commit()
    # The lookup misses, as it would if the invariant that a bot user is
    # kept once it acted (FR-08.19) were ever broken.
    monkeypatch.setattr(crud, "get_bot_user_refs", lambda **_: {})

    r = client.get(f"{API}/activity-log/", headers=owner)
    assert r.status_code == 200, r.text

    activity = search_activity_body(db, caller)
    [completed] = [row for row in activity["entries"] if row["what"] == "Completed"]
    assert completed["actor"] == "a deleted bot user"

    today = str(date.today())
    completions = list_completions_body(db, caller, since=today, until=today)
    assert [row["closed_by"] for row in completions["completions"]] == [
        "a deleted bot user"
    ]
