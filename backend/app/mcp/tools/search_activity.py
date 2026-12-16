"""
`search_activity` (spec #247, #248, #259): the activity log itself, narrowed
the way `GET /activity-log/` already narrows it — by kind of change, by task,
by project, by actor and by period — read as compact lines rather than a page
of raw entries an agent would have to sort "finished" out of by hand.

Built on `app.activity_log.read_activity` (#298), the reader both this tool
and the REST route call — not re-derived from `app.access`/`crud` the way
`search_tasks` is. The scope narrowing (ADR-0011), the all-or-nothing batch
rule, the tag exemption and the permission check are all that reader's own
code; this tool only maps its arguments onto the reader's narrowing and
turns each row it hands back into one compact line, straight through, with
nothing to serialise and re-parse: an MCP caller is always a bot
(ADR-0012), so there is no `restorable` or deletion id to read here even if
this tool wanted to show one — it never asks the reader to compute them,
rather than asking a route to compute and then hide them.

This tool's own job, once the reader has answered: naming who acted
(`app.mcp.conventions.actor_label_of`, which reads an `ActivityEntry` or
`list_completions`'s own `_Actor` down to `actor_label`'s convention — the
one reading-down step shared by this tool, `list_completions`'s own
`closed_by`, and `get_task`'s comment rows, #321), saying what
happened in one short phrase, and naming the task, project or tag (or, for
a batch, the selection) the entry is about — ported from the web UI's own
`ActivityDescription.tsx`, since there is no backend description of an
entry yet and this tool is the first thing besides a human reading the
page that needs one.

`actor` and the `since`/`until` widening are read through
`app.mcp.conventions.resolve_actor`/`since_datetime`/`until_datetime`:
settled here first, then moved there once `list_completions` (#260) needed
the exact same reading of a period and of who acted, rather than its own
copy of either. `narrow_with` is `app.mcp.conventions.narrow_hint`'s own
(#301), with this tool's own priority order.
"""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from mcp.server.mcpserver import Context
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlmodel import Session

from app import crud
from app.activity_details import (
    DETAILS_COMPLETED,
    DETAILS_STATUS,
    ActivityDetailsPublic,
    AssigneeRef,
    AttachmentAddedDetailsPublic,
    AttachmentDeletedDetailsPublic,
    CommentAddedDetailsPublic,
    CommentDeletedDetailsPublic,
    CommentEditedDetailsPublic,
    ProjectChangedDetailsPublic,
    ProjectCreatedDetailsPublic,
    ProjectDeletedDetailsPublic,
    ProjectRestoredDetailsPublic,
    TagCreatedDetailsPublic,
    TagDeletedDetailsPublic,
    TagMergedDetailsPublic,
    TagRenamedDetailsPublic,
    TaskAssignedDetailsPublic,
    TaskChangedDetailsPublic,
    TaskCompletedDetailsPublic,
    TaskCreatedDetailsPublic,
    TaskDeletedBatchPublic,
    TaskDeletedSinglePublic,
    TaskMovedDetailsPublic,
    TaskReopenedDetailsPublic,
    TaskRestoredBatchPublic,
    TaskRestoredSinglePublic,
    TasksBulkChangedDetailsPublic,
    TaskStatusChangedDetailsPublic,
    TaskUnassignedDetailsPublic,
    UnrecognizedDetailsPublic,
    decode_public,
)
from app.activity_log import ActivityNarrowing, read_activity
from app.api.deps import Caller
from app.mcp.conventions import (
    actor_label_of,
    list_result,
    narrow_hint,
    open_caller,
    refusal,
    resolve_actor,
    resolve_project_id,
    resolve_task_id,
    short_id,
    since_datetime,
    until_datetime,
)
from app.mcp.server import mcp_server
from app.models import (
    ActivityEntityType,
    ActivityEntry,
    ActivityKind,
    ActivityOrder,
    TaskStatus,
)
from app.refusals import Refusal

# How a status reads in a sentence, the backend's own copy of the web UI's
# `STATUS_LABELS` (`frontend/src/components/Tasks/statuses.tsx`) — this tool
# is the first thing on this side that renders an entry as a sentence at all.
_STATUS_LABELS = {
    TaskStatus.BACKLOG: "Backlog",
    TaskStatus.TODO: "To do",
    TaskStatus.IN_PROGRESS: "In progress",
    TaskStatus.WAITING: "Waiting",
    TaskStatus.REVIEW: "Review",
    TaskStatus.DONE: "Done",
}

# What each field is called when a "changed" entry lists what changed —
# ported from `ActivityDescription.tsx`'s own `FIELD_LABELS`.
_FIELD_LABELS = {
    "title": "title",
    "description": "description",
    "due_date": "due date",
    "scheduled_date": "scheduled date",
    "priority": "priority",
    "tags": "tags",
    "recurrence": "repeat",
}


@mcp_server.tool(
    annotations=ToolAnnotations(read_only_hint=True),
)
def search_activity(
    ctx: Context,
    kind: ActivityKind | None = None,
    task_id: str | None = None,
    project: str | None = None,
    actor: str | None = None,
    since: str | None = None,
    until: str | None = None,
    order: ActivityOrder = ActivityOrder.NEWEST,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> dict[str, Any]:
    """
    What has already happened — to one task, to one project, or across the
    whole account over a period — read from the activity log this bot user's
    `read_activity` grant opens (refused by name without it).

    `kind` groups the log the way a reader thinks about it rather than by
    its two dozen action names: `completed`, `created`, `changed`,
    `deleted`, `comments` or `tags`. The groups never overlap — closing
    several tasks in one act is `completed`, never `changed`, whichever act
    did it.

    `task_id` narrows to one task's own history: the entries about it, about
    the comments and files on it, and the batches that touched it, even
    though a batch is filed under only the first task it named. It takes a
    full id or the short prefix a compact line's own `id` prints, which only
    matches a live task — a deleted task's history still reads, but only by
    its full id from here on, once it is no longer there to prefix-match.
    `project` narrows to one project's chronology: the project itself, its
    tasks, and their comments and files, by a full id or by name
    case-insensitively. Either one outside this bot user's scope, or simply
    not there, is refused the way the API refuses it — never an empty
    history that would look like one with nothing in it.

    `actor` narrows to who acted: `self` (this bot user), `owner`, `any_bot`
    (any of the owner's bot users), or one bot user by name or id, resolved
    case-insensitively and refused by name if none matches — a deleted bot
    user's own entries still answer to its name (FR-08.19).

    `since` and `until` take a date — an ISO date, `today`, `tomorrow`, or
    `+<count>d` — read against the server's own date and widened to the
    whole day, so a closed calendar period ("last month") is named by its
    two dates rather than by exact moments: `since` from its start,
    exclusive, `until` through its end, inclusive.

    `order` reads `newest` or `oldest` first; `limit` and `offset` page
    through it. Nothing outside this bot user's scope ever appears, under
    any narrowing (ADR-0011); an entry about a task since deleted still
    reads, and nothing it says invites a restore only the owner can perform.

    Each result is one compact line: `at` (when), `actor` ("owner", or a bot
    user by name), `what` (one short phrase), and `subject` — the task,
    project or tag it happened to, with its id, or, for a batch, the
    selection it acted on; `null` for a comment or attachment entry whose
    recorded details cannot be read, rather than a guess at its task. `count` is every entry the filters matched, not
    only this page; a `truncated` answer names one filter (`narrow_with`)
    still free to narrow with.
    """
    with open_caller(ctx) as (session, caller):
        return search_activity_body(
            session,
            caller,
            kind=kind,
            task_id=task_id,
            project=project,
            actor=actor,
            since=since,
            until=until,
            order=order,
            limit=limit,
            offset=offset,
        )


def search_activity_body(
    session: Session,
    caller: Caller,
    *,
    kind: ActivityKind | None = None,
    task_id: str | None = None,
    project: str | None = None,
    actor: str | None = None,
    since: str | None = None,
    until: str | None = None,
    order: ActivityOrder = ActivityOrder.NEWEST,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """`search_activity`'s own body (#302): callable directly, with any session and any `Caller`, with no protocol in between."""
    try:
        resolved_task_id = (
            resolve_task_id(session, caller, task_id) if task_id is not None else None
        )
        resolved_project_id = (
            resolve_project_id(session, caller, project)
            if project is not None
            else None
        )
        actor_bot_user_id, by_bots, by_user = (
            resolve_actor(session, caller, actor)
            if actor is not None
            else (None, False, False)
        )
        since_at = since_datetime(since) if since is not None else None
        until_at = until_datetime(until) if until is not None else None

        page = read_activity(
            session,
            caller,
            ActivityNarrowing(
                kind=kind,
                task_id=resolved_task_id,
                project_id=resolved_project_id,
                actor_bot_user_id=actor_bot_user_id,
                by_bots=by_bots,
                by_user=by_user,
                since=since_at,
                until=until_at,
                order=order,
                skip=offset,
                limit=limit,
            ),
        )
    except Refusal as exc:
        raise refusal(exc) from exc

    rows = _rows(session, page.entries)

    narrow_with = narrow_hint(
        ("kind", kind is not None),
        ("task_id or project", task_id is not None or project is not None),
        ("actor", actor is not None),
        ("since or until", since is not None or until is not None),
    )
    return list_result(
        rows, key="entries", count=page.total, offset=offset, narrow_with=narrow_with
    )


# Rows: one compact line per entry


def _rows(session: Session, entries: Sequence[ActivityEntry]) -> list[dict[str, Any]]:
    bot_ids = {entry.actor_bot_user_id for entry in entries if entry.actor_bot_user_id}
    bots = crud.get_bot_user_refs(session=session, bot_user_ids=bot_ids)
    rows = []
    for entry in entries:
        # Decoded once per entry, not once per thing it is asked (`_describe`
        # and `_subject` both used to call `activity_details.decode`
        # separately, validating the heavier shapes — nested `TaskSnapshot`,
        # `AssigneeRef`, `FieldChange` — twice over for nothing).
        decoded = decode_public(entry.action, entry.details)
        rows.append(
            {
                "at": entry.created_at.isoformat() if entry.created_at else None,
                "actor": actor_label_of(entry, bots),
                "what": _describe(decoded),
                "subject": _subject(decoded, entry),
            }
        )
    return rows


# Subjects: the task, project, tag, or batch an entry is about


def _subject(
    decoded: ActivityDetailsPublic, entry: ActivityEntry
) -> dict[str, Any] | None:
    match decoded:
        # A batch deletion or restore names no task ids, only a count; a
        # bulk status change names them in `task_ids`. Either way the
        # subject is the selection, not any one task it happened to be
        # filed under (`app.activity_log._on_task`'s own reason) — the
        # three shapes a batch can take, matched by name rather than read
        # off which fields happen to be there (ADR-0011's all-or-nothing
        # batch).
        case TaskDeletedBatchPublic() | TaskRestoredBatchPublic():
            return {"type": "tasks", "count": decoded.task_count}
        case TasksBulkChangedDetailsPublic():
            return {
                "type": "tasks",
                "count": decoded.task_count,
                "ids": [short_id(uuid.UUID(i)) for i in decoded.task_ids],
            }
        case (
            CommentAddedDetailsPublic()
            | CommentEditedDetailsPublic()
            | CommentDeletedDetailsPublic()
            | AttachmentAddedDetailsPublic()
            | AttachmentDeletedDetailsPublic()
        ):
            return {
                "type": "task",
                "id": short_id(decoded.task.id),
                "title": decoded.task.title or "Untitled task",
            }
        case (
            ProjectCreatedDetailsPublic()
            | ProjectChangedDetailsPublic()
            | ProjectDeletedDetailsPublic()
            | ProjectRestoredDetailsPublic()
        ):
            return {
                "type": "project",
                "id": str(entry.entity_id),
                "name": decoded.name or "Untitled project",
            }
        case (
            TagCreatedDetailsPublic()
            | TagRenamedDetailsPublic()
            | TagDeletedDetailsPublic()
            | TagMergedDetailsPublic()
        ):
            return {
                "type": "tag",
                "id": str(entry.entity_id),
                "name": decoded.name or "Untitled tag",
            }
        case UnrecognizedDetailsPublic():
            return _unrecognized_subject(entry)
        case _:
            # Every task-shaped action but the three cases above: it names
            # one task, with a `title`.
            return {
                "type": "task",
                "id": short_id(entry.entity_id),
                "title": decoded.title or "Untitled task",
            }


def _unrecognized_subject(entry: ActivityEntry) -> dict[str, Any] | None:
    """
    The subject of a row whose `details` this module could not make sense
    of at all (`to_public`'s own degrade-one-line-not-the-page reasoning,
    #334). `entity_type` and `entity_id` are columns, reliable exactly when
    the details are not, so a task, project or tag is still named as what
    it is. A comment or attachment names its task only inside the details
    that failed to decode, so it gets no subject rather than a guessed one:
    its own id under `task` would be a handle to a task that does not exist.
    The web UI's `entryWords.ts` drops the link for the same two.
    """
    match entry.entity_type:
        case ActivityEntityType.TASK:
            return {
                "type": "task",
                "id": short_id(entry.entity_id),
                "title": "Untitled task",
            }
        case ActivityEntityType.PROJECT:
            return {
                "type": "project",
                "id": str(entry.entity_id),
                "name": "Untitled project",
            }
        case ActivityEntityType.TAG:
            return {"type": "tag", "id": str(entry.entity_id), "name": "Untitled tag"}
        case _:
            return None


# What happened: one short phrase per action, ported from the web UI's own
# `ActivityDescription.tsx` — there is no backend description of an entry
# yet, and this tool is the first thing besides that page that needs one.


def _describe(decoded: ActivityDetailsPublic) -> str:  # noqa: PLR0911
    match decoded:
        case TaskCreatedDetailsPublic():
            project = decoded.task.project
            return "Created" + (f" in {project.name}" if project is not None else "")
        case TaskChangedDetailsPublic():
            fields = ", ".join(
                _FIELD_LABELS.get(name, name) for name in decoded.changes
            )
            return f"Changed {fields}" if fields else "Changed"
        case TaskCompletedDetailsPublic():
            return "Completed"
        case TaskReopenedDetailsPublic():
            return "Reopened"
        case TaskStatusChangedDetailsPublic():
            to = decoded.to
            return f"Moved to {_STATUS_LABELS.get(to, to)}"
        case TaskDeletedSinglePublic():
            return _with_count("Deleted", decoded.subtask_count, "subtask")
        case TaskDeletedBatchPublic():
            return "Deleted"  # the count is in the subject, not here
        case TaskRestoredSinglePublic():
            return _with_count("Restored", decoded.subtask_count, "subtask")
        case TaskRestoredBatchPublic():
            return "Restored"
        case TaskMovedDetailsPublic():
            from_name = (
                decoded.from_project.name if decoded.from_project else "no project"
            )
            to_name = decoded.to_project.name if decoded.to_project else "no project"
            return f"Moved from {from_name} to {to_name}"
        case TaskAssignedDetailsPublic():
            return f"Assigned to {_assignee_label(decoded.assignee)}"
        case TaskUnassignedDetailsPublic():
            # Named only for a bot user, the same asymmetry
            # `ActivityDescription.tsx`'s own `task_unassigned` case has:
            # the owner is always "you" to themselves, so naming a
            # previous human assignee says nothing a reader does not
            # already know.
            previous = decoded.previous_assignee
            if previous is not None and previous.type == "bot_user":
                return f"Unassigned (was {_assignee_label(previous)})"
            return "Unassigned"
        case TasksBulkChangedDetailsPublic():
            count = decoded.task_count
            said = _describe_batch_changes(decoded.changes)
            base = f"Changed {count} task{'' if count == 1 else 's'}"
            return f"{base}: {said}" if said else base
        case ProjectCreatedDetailsPublic():
            return "Created"
        case ProjectChangedDetailsPublic():
            fields = ", ".join(decoded.changes)
            return f"Changed {fields}" if fields else "Changed"
        case ProjectDeletedDetailsPublic():
            return _with_count("Deleted", decoded.task_count, "task")
        case ProjectRestoredDetailsPublic():
            return _with_count("Restored", decoded.task_count, "task")
        case CommentAddedDetailsPublic():
            return "Commented"
        case CommentEditedDetailsPublic():
            return "Edited a comment"
        case CommentDeletedDetailsPublic():
            return "Deleted a comment"
        case AttachmentAddedDetailsPublic():
            return f"Attached “{decoded.filename}”"
        case AttachmentDeletedDetailsPublic():
            return f"Removed “{decoded.filename}”"
        case TagCreatedDetailsPublic():
            return "Created"
        case TagRenamedDetailsPublic():
            old = decoded.changes["name"].from_
            return f"Renamed from “{old}”" if old else "Renamed"
        case TagMergedDetailsPublic():
            said = (
                "Merged "
                + ", ".join(f"“{name}”" for name in decoded.sources)
                + " into it"
            )
            tasks = decoded.task_count
            if tasks:
                said += f", moving {tasks} task{'' if tasks == 1 else 's'} onto it"
            return said
        case TagDeletedDetailsPublic():
            tasks = decoded.task_count
            if tasks:
                return f"Deleted, removed from {tasks} task{'' if tasks == 1 else 's'}"
            return "Deleted"
        case UnrecognizedDetailsPublic():
            # A row this module could not make sense of at all — see
            # `to_public`'s own reasoning: one bad entry costs its own
            # line, said plainly, rather than the whole page.
            return "Something changed"


def _with_count(verb: str, count: int | None, noun: str) -> str:
    if not count:
        return verb
    return f"{verb} with {count} {noun}{'' if count == 1 else 's'}"


def _assignee_label(assignee: AssigneeRef | None) -> str:
    if assignee is None:
        return "nobody"
    if assignee.type == "bot_user":
        return f"the bot user {assignee.name}"
    return "owner"


def _describe_batch_changes(changes: dict[str, Any]) -> str:
    """
    What a batch did, in the words `frontend/src/components/Activity/
    entryWords.ts`'s own `describeBatch` uses (that file absorbed
    `ActivityDescription.tsx`'s copy in #300).

    Its checks run in `describeBatch`'s order: first the pre-statuses
    `completed` key (`DETAILS_COMPLETED`, "completed" or "reopened", #339),
    then `status`.

    Those two tests are one of three places that decide whether a batch
    counts as a completion (#321): `app.activity_log._BULK_COMPLETION` is
    what the log's own `kind=completed` filter narrows by, and
    `describeBatch` decides the same thing a third time for the web UI. See
    `_BULK_COMPLETION`'s own comment for why a shared constant cannot cross
    the Python/TypeScript line. This site is registered in
    `app.activity_details.BATCH_COMPLETION_SITES`, and
    `tests/app/test_batch_completion_rule.py` keeps it and the filter from
    disagreeing, over rows today's writer produces and over legacy ones.
    """
    said = []
    # Batches from before statuses recorded `completed` instead (#339).
    if DETAILS_COMPLETED in changes:
        said.append("completed" if changes[DETAILS_COMPLETED] else "reopened")
    if DETAILS_STATUS in changes:
        status = changes[DETAILS_STATUS]
        said.append(
            "completed"
            if status == TaskStatus.DONE
            else f"moved to {_STATUS_LABELS.get(status, status)}"
        )
    if "priority" in changes:
        priority = changes["priority"]
        said.append(f"priority {priority}" if priority else "priority cleared")
    if "due_date" in changes:
        due_date = changes["due_date"]
        said.append(f"due {due_date}" if due_date else "due date cleared")
    if "scheduled_date" in changes:
        scheduled_date = changes["scheduled_date"]
        said.append(
            f"scheduled {scheduled_date}"
            if scheduled_date
            else "scheduled date cleared"
        )
    project = changes.get("project")
    if project and project.get("name"):
        said.append(f"moved to {project['name']}")
    added = changes.get("added_tags")
    if added:
        said.append(f"tagged {', '.join(added)}")
    removed = changes.get("removed_tags")
    if removed:
        said.append(f"untagged {', '.join(removed)}")
    return ", ".join(said)
