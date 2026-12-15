"""
A task's scheduled date: the day it is planned to be worked on (#367).

It sits beside the due date and never moves it: setting, moving or clearing
one leaves the other where it was. Any task takes one (root or subtask,
recurring or not), and a recurring series never carries it from one
occurrence to the next.
"""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.utils.accounts import (
    READ_ONLY,
    create_project,
    create_recurring_task,
    create_task_record,
    create_user_headers,
    issue_bot_headers,
)

API = settings.API_V1_STR

Headers = dict[str, str]


@pytest.fixture
def owner(client: TestClient, db: Session) -> Headers:
    return create_user_headers(client, db)


def _patch(client: TestClient, headers: Headers, task_id: str, **fields: object) -> Any:
    return client.patch(f"{API}/tasks/{task_id}", headers=headers, json=fields)


def _read(client: TestClient, headers: Headers, task_id: str) -> dict[str, Any]:
    r = client.get(f"{API}/tasks/{task_id}", headers=headers)
    assert r.status_code == 200, r.text
    task: dict[str, Any] = r.json()
    return task


def _listed(client: TestClient, headers: Headers, task_id: str) -> dict[str, Any]:
    r = client.get(f"{API}/tasks/", headers=headers)
    assert r.status_code == 200, r.text
    return next(task for task in r.json()["data"] if task["id"] == task_id)


# --- Create, read, update -----------------------------------------------------


def test_a_task_has_no_scheduled_date_unless_given_one(
    client: TestClient, owner: Headers
) -> None:
    task = create_task_record(client, owner, "Unplanned")

    assert task["scheduled_date"] is None
    assert _read(client, owner, task["id"])["scheduled_date"] is None


def test_a_scheduled_date_round_trips_on_create_read_and_list(
    client: TestClient, owner: Headers
) -> None:
    task = create_task_record(
        client, owner, "File the taxes", scheduled_date="2026-12-17"
    )

    assert task["scheduled_date"] == "2026-12-17"
    assert _read(client, owner, task["id"])["scheduled_date"] == "2026-12-17"
    assert _listed(client, owner, task["id"])["scheduled_date"] == "2026-12-17"


def test_an_update_sets_moves_and_clears_the_scheduled_date(
    client: TestClient, owner: Headers
) -> None:
    task_id = create_task_record(client, owner, "File the taxes")["id"]

    r = _patch(client, owner, task_id, scheduled_date="2026-12-17")
    assert r.status_code == 200, r.text
    assert r.json()["scheduled_date"] == "2026-12-17"

    r = _patch(client, owner, task_id, scheduled_date="2026-12-18")
    assert r.status_code == 200, r.text
    assert _read(client, owner, task_id)["scheduled_date"] == "2026-12-18"

    # An update that does not name it leaves it alone.
    r = _patch(client, owner, task_id, title="File the taxes, finally")
    assert r.status_code == 200, r.text
    assert _read(client, owner, task_id)["scheduled_date"] == "2026-12-18"

    r = _patch(client, owner, task_id, scheduled_date=None)
    assert r.status_code == 200, r.text
    assert _read(client, owner, task_id)["scheduled_date"] is None


# --- Independent of the due date ----------------------------------------------


def test_the_scheduled_date_never_moves_the_due_date(
    client: TestClient, owner: Headers
) -> None:
    task_id = create_task_record(
        client, owner, "Renew the passport", due_date="2026-12-31"
    )["id"]

    _patch(client, owner, task_id, scheduled_date="2026-12-20")
    assert _read(client, owner, task_id)["due_date"] == "2026-12-31"

    _patch(client, owner, task_id, scheduled_date=None)
    assert _read(client, owner, task_id)["due_date"] == "2026-12-31"


def test_the_due_date_never_moves_the_scheduled_date(
    client: TestClient, owner: Headers
) -> None:
    task_id = create_task_record(
        client, owner, "Renew the passport", scheduled_date="2026-12-20"
    )["id"]

    _patch(client, owner, task_id, due_date="2026-12-31")
    assert _read(client, owner, task_id)["scheduled_date"] == "2026-12-20"

    _patch(client, owner, task_id, due_date=None)
    assert _read(client, owner, task_id)["scheduled_date"] == "2026-12-20"


def test_a_task_can_be_scheduled_after_its_due_date(
    client: TestClient, owner: Headers
) -> None:
    """Planning to be late is allowed; the warning is the page's business."""
    task = create_task_record(
        client,
        owner,
        "Late on purpose",
        due_date="2026-12-10",
        scheduled_date="2026-12-20",
    )

    assert (task["due_date"], task["scheduled_date"]) == ("2026-12-10", "2026-12-20")


# --- Subtasks and recurring tasks ---------------------------------------------


def test_a_subtask_takes_a_scheduled_date_of_its_own(
    client: TestClient, owner: Headers
) -> None:
    parent = create_task_record(client, owner, "Move house")
    child = create_task_record(
        client,
        owner,
        "Pack the books",
        parent_id=parent["id"],
        scheduled_date="2026-12-19",
    )

    assert child["scheduled_date"] == "2026-12-19"
    # Planning is per task: the parent stays unplanned.
    assert _read(client, owner, parent["id"])["scheduled_date"] is None

    r = _patch(client, owner, child["id"], scheduled_date="2026-12-21")
    assert r.status_code == 200, r.text
    assert r.json()["scheduled_date"] == "2026-12-21"


def test_scheduling_a_recurring_occurrence_needs_no_scope(
    client: TestClient, owner: Headers
) -> None:
    """`due_date_scope` is about the due date only (FR-01.17)."""
    task = create_recurring_task(client, owner, date(2026, 12, 14))

    r = _patch(client, owner, task["id"], scheduled_date="2026-12-12")
    assert r.status_code == 200, r.text
    assert r.json()["scheduled_date"] == "2026-12-12"
    assert r.json()["due_date"] == "2026-12-14"

    r = _patch(client, owner, task["id"], scheduled_date=None)
    assert r.status_code == 200, r.text
    assert r.json()["scheduled_date"] is None


def test_a_scheduled_date_is_refused_a_scope_it_does_not_need(
    client: TestClient, owner: Headers
) -> None:
    task = create_recurring_task(client, owner, date(2026, 12, 14))

    r = _patch(
        client,
        owner,
        task["id"],
        scheduled_date="2026-12-12",
        due_date_scope="this_occurrence",
    )

    assert r.status_code == 400, r.text


def test_the_next_occurrence_starts_with_no_scheduled_date(
    client: TestClient, owner: Headers
) -> None:
    task = create_recurring_task(
        client, owner, date(2026, 12, 14), scheduled_date="2026-12-12"
    )
    create_task_record(
        client,
        owner,
        "Fill the watering can",
        parent_id=task["id"],
        scheduled_date="2026-12-11",
    )

    r = _patch(client, owner, task["id"], status="done", subtasks="leave_uncompleted")
    assert r.status_code == 200, r.text

    r = client.get(f"{API}/tasks/", headers=owner)
    [successor] = [
        t
        for t in r.json()["data"]
        if t["title"] == "Water the plants" and t["status"] == "todo"
    ]
    # The series follows its due date exactly as before: a week on.
    assert successor["due_date"] == "2026-12-21"
    assert successor["scheduled_date"] is None
    [child_copy] = [t for t in r.json()["data"] if t["parent_id"] == successor["id"]]
    assert child_copy["title"] == "Fill the watering can"
    assert child_copy["scheduled_date"] is None


def test_the_series_keeps_its_anchor_when_an_occurrence_was_scheduled_elsewhere(
    client: TestClient, owner: Headers
) -> None:
    """A scheduled date far from the due date never shifts the series."""
    task = create_recurring_task(client, owner, date(2026, 12, 14))
    _patch(client, owner, task["id"], scheduled_date="2026-12-30")

    _patch(client, owner, task["id"], status="done")

    r = client.get(f"{API}/tasks/", headers=owner)
    [successor] = [
        t
        for t in r.json()["data"]
        if t["title"] == "Water the plants" and t["status"] == "todo"
    ]
    assert successor["due_date"] == "2026-12-21"


# --- Batches ------------------------------------------------------------------


def test_a_batch_sets_and_clears_the_scheduled_date(
    client: TestClient, owner: Headers
) -> None:
    first = create_task_record(client, owner, "One", due_date="2026-12-31")["id"]
    second = create_task_record(client, owner, "Two")["id"]

    r = client.post(
        f"{API}/tasks/bulk",
        headers=owner,
        json={"task_ids": [first, second], "scheduled_date": "2026-12-18"},
    )
    assert r.status_code == 200, r.text
    assert _read(client, owner, first)["scheduled_date"] == "2026-12-18"
    assert _read(client, owner, second)["scheduled_date"] == "2026-12-18"
    assert _read(client, owner, first)["due_date"] == "2026-12-31"

    r = client.post(
        f"{API}/tasks/bulk",
        headers=owner,
        json={"task_ids": [first, second], "scheduled_date": None},
    )
    assert r.status_code == 200, r.text
    assert _read(client, owner, first)["scheduled_date"] is None
    assert _read(client, owner, second)["scheduled_date"] is None
    assert _read(client, owner, first)["due_date"] == "2026-12-31"


def test_a_batch_schedules_a_recurring_occurrence(
    client: TestClient, owner: Headers
) -> None:
    """Unlike its due date, an occurrence's plan can be set in a batch."""
    task = create_recurring_task(client, owner, date(2026, 12, 14))

    r = client.post(
        f"{API}/tasks/bulk",
        headers=owner,
        json={"task_ids": [task["id"]], "scheduled_date": "2026-12-12"},
    )

    assert r.status_code == 200, r.text
    assert _read(client, owner, task["id"])["scheduled_date"] == "2026-12-12"


# --- Bot users ----------------------------------------------------------------


def test_a_bot_user_schedules_a_task_within_its_grants(
    client: TestClient, owner: Headers
) -> None:
    project_id = create_project(client, owner)
    task_id = create_task_record(client, owner, "Triage", project_id=project_id)["id"]
    bot = issue_bot_headers(
        client,
        owner,
        project_ids=[project_id],
        permissions={"read_tasks": True, "update_tasks": True},
    )

    r = _patch(client, bot, task_id, scheduled_date="2026-12-18")

    assert r.status_code == 200, r.text
    assert _read(client, owner, task_id)["scheduled_date"] == "2026-12-18"


def test_a_bot_user_without_the_grant_cannot_schedule_a_task(
    client: TestClient, owner: Headers
) -> None:
    project_id = create_project(client, owner)
    task_id = create_task_record(client, owner, "Triage", project_id=project_id)["id"]
    bot = issue_bot_headers(
        client, owner, project_ids=[project_id], permissions=READ_ONLY
    )

    r = _patch(client, bot, task_id, scheduled_date="2026-12-18")

    assert r.status_code == 403, r.text
    assert _read(client, owner, task_id)["scheduled_date"] is None
