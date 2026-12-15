"""
One rule, independently written three times (#321): a `tasks_bulk_changed`
entry whose `changes.status` is `done` counts as a completion rather than a
plain status move. `app.activity_log._BULK_COMPLETION` is what the log's
own `kind=completed` filter narrows by; `app.mcp.tools.search_activity.
_describe_batch_changes` decides whether the MCP tool's narration calls the
same entry "completed"; `frontend/src/components/Activity/entryWords.ts`'s
own `describeBatch` decides it a third time, for the web UI. Nothing ties
the three together, and a shared constant cannot cross the Python/
TypeScript line here — see `_describe_batch_changes`'s own docstring for
why the generated client carries the shape (`TasksBulkChangedDetailsPublic`,
`TaskStatus`) but not the rule itself, which is a function, not a schema.

So this is the fix the issue itself calls the cheapest honest one: a test
that fails the moment the filter and a narration disagree, rather than an
abstraction that only discourages drift. It builds one real batch entry per
status Taskly has (plus one batch that changes something else entirely),
reads it back through the real `kind=completed` filter, and runs the real
MCP narration over the entry's own stored `changes` dict — never a
hand-built one either side could get subtly wrong in the same way.

Rows written through today's writer always carry `status`, so a test built
only from them cannot see a batch written before statuses existed — the one
shape where the sites did disagree (#339). The second half of this file
inserts that shape straight into the table, holds each site to the
frontend's verdict on it, and derives the list of Python sites from the
source rather than from this comment (`app.activity_details.
BATCH_COMPLETION_SITES`).

The third site, the frontend narration, cannot run from a Python test at
all — no Python process can import a TypeScript module.
`frontend/src/components/Activity/entryWords.test.ts`'s own
`tasks_bulk_changed` cases are what stand guard there, and `describeBatch`'s
own docstring points back here, the way this file's functions point at it.
"""

import ast
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import app
from app.activity_details import BATCH_COMPLETION_SITES, DETAILS_COMPLETED
from app.core.config import settings
from app.mcp.tools.search_activity import _describe_batch_changes, search_activity_body
from app.models import ActivityAction, ActivityEntityType, ActivityEntry, TaskStatus
from tests.utils.accounts import (
    ALL_PERMISSIONS,
    create_project,
    create_task,
    create_user_headers,
    my_id,
)
from tests.utils.mcp import bot_headers
from tests.utils.mcp_body import caller_for

API = settings.API_V1_STR

Headers = dict[str, str]
Judge = Callable[[TestClient, Headers, dict[str, Any]], bool]

# Every status Taskly has, plus `None` standing for a batch that changed
# something else entirely (no `status` key at all) — the one case the
# predicate and the narration both have to leave out of "completed" too.
_CASES: list[TaskStatus | None] = [*TaskStatus, None]


@pytest.mark.parametrize("status", _CASES, ids=lambda s: s.value if s else "no_status")
def test_the_completed_filter_and_the_mcp_narration_agree(
    client: TestClient, db: Session, status: TaskStatus | None
) -> None:
    owner = create_user_headers(client, db)
    project_id = create_project(client, owner)
    ids = [
        create_task(client, owner, project_id=project_id, title=f"T{n}")
        for n in range(2)
    ]
    if status is not None:
        # Every task starts in To do. A batch that "changes" a task to the
        # status it is already in writes no entry at all (`app.activity._write`
        # only logs a transaction that actually changed something) — which
        # would make this test pass for the wrong reason, by finding no entry
        # rather than finding one both sides agree about. An intermediate move
        # to some other status first guarantees the batch under test is a
        # real transition, whatever status it targets.
        intermediate = (
            TaskStatus.WAITING
            if status is not TaskStatus.WAITING
            else TaskStatus.BACKLOG
        )
        r = client.post(
            f"{API}/tasks/bulk",
            headers=owner,
            json={"task_ids": ids, "status": intermediate.value},
        )
        assert r.status_code == 200, r.text
        body: dict[str, Any] = {"task_ids": ids, "status": status.value}
    else:
        body = {"task_ids": ids, "priority": "P1"}
    r = client.post(f"{API}/tasks/bulk", headers=owner, json=body)
    assert r.status_code == 200, r.text

    completed = client.get(
        f"{API}/activity-log/", headers=owner, params={"kind": "completed"}
    ).json()
    filter_says_completion = any(
        e["action"] == "tasks_bulk_changed" for e in completed["data"]
    )

    # Newest first (the feed's default order): the batch under test, not the
    # intermediate move also made above for statuses other than `None`.
    everything = client.get(f"{API}/activity-log/", headers=owner).json()["data"]
    [raw_entry, *_] = [e for e in everything if e["action"] == "tasks_bulk_changed"]
    narrated = _describe_batch_changes(raw_entry["details"]["changes"])
    narration_says_completion = "completed" in narrated

    assert filter_says_completion == narration_says_completion, (
        f"status={status}: kind=completed filter said {filter_says_completion}, "
        f"but the MCP narration ({narrated!r}) said {narration_says_completion}"
    )


# --- Rows the current writer can no longer produce (#339) ------------------
#
# Every case above is written through today's writer, which always records
# `status`. A batch written before statuses existed (`git show bf776bf^:
# backend/app/api/routes/tasks.py`'s own `_batch_summary`) recorded
# `completed: true/false` and no `status` at all — and only a row inserted
# straight into the table, the way `tests/api/routes/
# test_activity_log_historical_shapes.py` inserts its own, can show what the
# sites make of it. The expected verdicts are not "whatever the sites agree
# on": they are the frontend's own (`entryWords.ts`'s `describeBatch` says
# "completed" for `true` and "reopened" for `false`), which #339 settled as
# the right answer — a legacy batch completion was a completion.


def _insert_legacy_batch(
    db: Session, owner_id: uuid.UUID, task_ids: list[str], completed: bool
) -> uuid.UUID:
    entry = ActivityEntry(
        owner_id=owner_id,
        actor_id=owner_id,
        action=ActivityAction.TASKS_BULK_CHANGED,
        entity_type=ActivityEntityType.TASK,
        entity_id=uuid.UUID(task_ids[0]),
        details={
            "task_count": len(task_ids),
            "task_ids": task_ids,
            "changes": {"completed": completed},
        },
    )
    db.add(entry)
    db.commit()
    return entry.id


def _ids_of_kind(client: TestClient, owner: Headers, kind: str) -> set[str]:
    r = client.get(f"{API}/activity-log/", headers=owner, params={"kind": kind})
    assert r.status_code == 200, r.text
    return {e["id"] for e in r.json()["data"]}


def _filter_judge(client: TestClient, owner: Headers, entry: dict[str, Any]) -> bool:
    return entry["id"] in _ids_of_kind(client, owner, "completed")


def _narration_judge(
    _client: TestClient, _owner: Headers, entry: dict[str, Any]
) -> bool:
    return "completed" in _describe_batch_changes(entry["details"]["changes"])


# One judge per Python site, keyed by the name the site registers under in
# `app.activity_details.BATCH_COMPLETION_SITES`: each answers "does this
# site call this entry a completion?" from the entry as the API returns it.
_JUDGES: dict[str, Judge] = {
    "app.activity_log._BULK_COMPLETION": _filter_judge,
    "app.mcp.tools.search_activity._describe_batch_changes": _narration_judge,
}


@pytest.mark.parametrize("completed", [True, False], ids=["completed", "reopened"])
@pytest.mark.parametrize("site", sorted(_JUDGES))
def test_each_site_reads_a_pre_statuses_batch_as_the_frontend_does(
    client: TestClient, db: Session, site: str, completed: bool
) -> None:
    owner = create_user_headers(client, db)
    owner_id = uuid.UUID(my_id(client, owner))
    project_id = create_project(client, owner)
    ids = [
        create_task(client, owner, project_id=project_id, title=f"T{n}")
        for n in range(2)
    ]
    entry_id = _insert_legacy_batch(db, owner_id, ids, completed)

    everything = client.get(f"{API}/activity-log/", headers=owner).json()["data"]
    [entry] = [e for e in everything if e["id"] == str(entry_id)]

    assert _JUDGES[site](client, owner, entry) is completed, (
        f"{site} disagrees with entryWords.ts's describeBatch over a "
        f"pre-statuses batch with completed={completed}"
    )


@pytest.mark.parametrize("completed", [True, False], ids=["completed", "reopened"])
def test_a_pre_statuses_batch_reads_as_what_it_did_end_to_end(
    client: TestClient, db: Session, completed: bool
) -> None:
    """
    The same legacy rows through the whole of each reader rather than one
    site: the `kind=changed` filter (the completion filter's own negation)
    gives up exactly the rows `kind=completed` takes, and `search_activity`
    says what the batch did.
    """
    owner = create_user_headers(client, db)
    owner_id = uuid.UUID(my_id(client, owner))
    project_id = create_project(client, owner)
    ids = [
        create_task(client, owner, project_id=project_id, title=f"T{n}")
        for n in range(2)
    ]
    entry_id = str(_insert_legacy_batch(db, owner_id, ids, completed))

    assert (entry_id in _ids_of_kind(client, owner, "completed")) is completed
    assert (entry_id in _ids_of_kind(client, owner, "changed")) is not completed

    headers = bot_headers(
        client, owner, project_ids=[project_id], permissions=ALL_PERMISSIONS
    )
    result = search_activity_body(db, caller_for(db, headers))
    whats = [row["what"] for row in result["entries"]]
    said = "completed" if completed else "reopened"
    assert f"Changed 2 tasks: {said}" in whats


def test_a_batch_that_changed_something_else_stays_a_change(
    client: TestClient, db: Session
) -> None:
    """Neither key at all: the legacy branch must not pull it out of `changed`."""
    owner = create_user_headers(client, db)
    project_id = create_project(client, owner)
    ids = [
        create_task(client, owner, project_id=project_id, title=f"T{n}")
        for n in range(2)
    ]
    r = client.post(
        f"{API}/tasks/bulk", headers=owner, json={"task_ids": ids, "priority": "P1"}
    )
    assert r.status_code == 200, r.text
    everything = client.get(f"{API}/activity-log/", headers=owner).json()["data"]
    [entry] = [e for e in everything if e["action"] == "tasks_bulk_changed"]

    assert entry["id"] in _ids_of_kind(client, owner, "changed")
    assert entry["id"] not in _ids_of_kind(client, owner, "completed")


# --- Every Python site is registered, and every registered site is judged --
#
# The sites above are not a list somebody remembers to extend: each one
# registers its dotted name in `app.activity_details.BATCH_COMPLETION_SITES`,
# and these tests derive what must be registered from the source itself. A
# site that reads a pre-statuses batch has to spell its key as
# `DETAILS_COMPLETED` (the bare string is refused below), so any top-level
# definition under `app/` that names `DETAILS_COMPLETED` is a site — and a
# fourth one, unregistered or registered without a judge here, fails.
#
# `frontend/src/components/Activity/entryWords.ts`'s `describeBatch` is the
# one site no Python test can import or scan: it is the single hand-kept
# entry, guarded by `entryWords.test.ts`'s own `tasks_bulk_changed` cases.

_APP = Path(app.__file__).parent


def _modules() -> list[tuple[str, ast.Module]]:
    found = []
    for path in sorted(_APP.rglob("*.py")):
        if "alembic" in path.relative_to(_APP).parts:
            continue
        dotted = ".".join(("app", *path.relative_to(_APP).with_suffix("").parts))
        found.append((dotted.removesuffix(".__init__"), ast.parse(path.read_text())))
    return found


def _top_level_names(node: ast.stmt) -> list[str]:
    match node:
        case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
            return [node.name]
        case ast.Assign():
            return [t.id for t in node.targets if isinstance(t, ast.Name)]
        case ast.AnnAssign(target=ast.Name(id=name)):
            return [name]
    return []


def _names_completed_key(node: ast.stmt) -> bool:
    return any(
        (isinstance(n, ast.Name) and n.id == "DETAILS_COMPLETED")
        or (isinstance(n, ast.Attribute) and n.attr == "DETAILS_COMPLETED")
        for n in ast.walk(node)
    )


def _sites_in_source() -> set[str]:
    sites = set()
    for module, tree in _modules():
        for node in tree.body:
            names = _top_level_names(node)
            if "DETAILS_COMPLETED" in names or not _names_completed_key(node):
                # The constant's own definition is not a site.
                continue
            sites.update(f"{module}.{name}" for name in names)
    return sites


def test_every_python_site_is_registered() -> None:
    assert _sites_in_source() == set(BATCH_COMPLETION_SITES), (
        "A top-level definition under app/ reads the pre-statuses "
        "`DETAILS_COMPLETED` key: register it in "
        "app.activity_details.BATCH_COMPLETION_SITES and give it a judge in "
        "this file's _JUDGES, or drop a registration nothing uses any more."
    )


def test_every_registered_site_is_judged() -> None:
    assert set(_JUDGES) == set(BATCH_COMPLETION_SITES)


def _is_bare_completed_key(node: ast.AST) -> bool:
    def is_key(n: ast.AST) -> bool:
        return isinstance(n, ast.Constant) and n.value == DETAILS_COMPLETED

    match node:
        case ast.Subscript(slice=key):
            return is_key(key)
        case ast.Call(func=ast.Attribute(attr="get"), args=[key, *_]):
            return is_key(key)
        case ast.Compare(left=key, ops=[ast.In() | ast.NotIn()]):
            return is_key(key)
    return False


def test_no_site_spells_the_pre_statuses_key_by_hand() -> None:
    """What keeps the scan above honest: a key spelt as a string escapes it."""
    offenders = [
        f"{module}:{node.lineno}"
        for module, tree in _modules()
        for node in ast.walk(tree)
        if _is_bare_completed_key(node)
    ]
    assert offenders == [], (
        f"Read a batch's legacy key as DETAILS_COMPLETED, not a string: {offenders}"
    )
