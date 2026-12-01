import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from app import activity, crud, deletions, tasks
from app.api import access
from app.api.access import TaskAction
from app.api.deps import Caller, CallerDep, CurrentUser, SessionDep
from app.models import (
    ActivityAction,
    BulkResult,
    Message,
    Project,
    TaskBulkDelete,
    TaskBulkUpdate,
    TaskCreate,
    TaskPublic,
    TaskQuery,
    TaskRefusal,
    TasksPublic,
    TaskStatus,
    TaskUpdate,
)
from app.read_models import task_publics
from app.refusals import RefusalCode

router = APIRouter(prefix="/tasks", tags=["tasks"])

# Kept for the bulk path's own `TaskRefusal` shape (a list entry, not an HTTP
# body): `app.tasks.complete` is what the single-task `PATCH` now raises this
# code through, as a `Refusal` (#279); a batch has no operation of its own
# yet, so it keeps assembling this one refusal inline, from the same code.
OPEN_SUBTASKS_CODE = RefusalCode.TASK_HAS_UNCOMPLETED_SUBTASKS.value

# Deleting takes the whole subtree with it, so the same shape of refusal guards
# it: the request has to confirm the cascade before anything goes (FR-01.12).
# `app.tasks.delete` is what the single-task `DELETE` now raises this code
# through, as a `Refusal` (#282); a batch has no operation of its own yet, so
# it keeps assembling this one refusal inline, from the same code.
HAS_SUBTASKS_CODE = RefusalCode.TASK_HAS_SUBTASKS.value

# A later occurrence already exists: reopening this one would leave the series
# with two open occurrences (FR-01.16). Kept alongside `RefusalCode.
# OCCURRENCE_SUPERSEDED`, which `app.tasks._check_recurrence_update` now
# raises through (#282), for the bulk path below, which raises its own
# `TaskRefusal` rather than calling through to that check.
OCCURRENCE_SUPERSEDED_CODE = RefusalCode.OCCURRENCE_SUPERSEDED.value


@router.get("/", response_model=TasksPublic)
def read_tasks(
    session: SessionDep,
    caller: CallerDep,
    query: Annotated[TaskQuery, Query()],
) -> Any:
    """
    Retrieve the current user's tasks, across all of their projects, narrowed
    and ordered by the query.

    With no `sort`, the newest filed task comes first. (Before the task list
    became a list of lines this was the most pressing first; ask for
    `sort=priority` to get that order.)

    A bot user gets only the tasks of the projects in its scope, and never the
    archive.
    """
    if query.assigned_to_bots and query.assignee_id == caller.owner_id:
        # The owner is never a bot user, so the two could only list nothing;
        # that is a question to refuse, not an empty answer. (A bot user's id
        # alongside is fine: it narrows to that one.)
        raise HTTPException(
            status_code=422,
            detail="Ask for tasks on bot users or for the owner's, not both",
        )
    if query.archived:
        access.refuse_archived_for_bot(caller)
    if query.project_id is not None:
        # 404 rather than an empty list: a project the user cannot see is not a
        # project with no tasks.
        access.get_project(session, caller, query.project_id)
    else:
        access.authorize_tasks(caller, TaskAction.READ)
    if query.parent_id is not None:
        # Likewise for a parent: a task the caller cannot read is not a task
        # without subtasks.
        access.get_task(session, caller, query.parent_id, TaskAction.READ)

    task_rows, count = crud.get_tasks(
        session=session,
        owner_id=caller.owner_id,
        query=query,
        project_ids=caller.project_ids if caller.bot else None,
    )
    return TasksPublic(data=task_publics(session, task_rows), count=count)


@router.post("/", response_model=TaskPublic)
def create_task(*, session: SessionDep, caller: CallerDep, task_in: TaskCreate) -> Any:
    """
    Create a task, or a subtask of one. A task created without a project lands
    in the Inbox; a subtask follows its parent's project instead.

    A task starts in `todo` unless the request names another status. A task
    created with a recurrence is the first occurrence of its series; the
    occurrences after it start in `todo` too.

    A bot user creates only where its scope reaches — the Inbox included, which
    has to be in its scope like any other project. It applies its owner's tags
    freely, and needs the permission to create tags for a name that is not one
    yet (FR-08.9).

    Every rule above is `app.tasks.create`'s own (#275, #281); this route
    keeps only binding the request and shaping the response.
    """
    result = tasks.create(session, caller, task_in)
    [public] = task_publics(
        session, [result.task], projects={result.task.id: result.project.id}
    )
    return public


# A batch is one act over a selection, and it lands whole or not at all: the
# refusals say which tasks stood in the way and why, so the rest can be sent
# again without them (story 29).
BULK_REFUSED_STATUS = 409
BULK_REFUSED_CODE = "bulk_refused"


def _bulk_refusal(refusals: list[TaskRefusal]) -> HTTPException:
    return HTTPException(
        status_code=BULK_REFUSED_STATUS,
        detail={
            "code": BULK_REFUSED_CODE,
            "message": (
                f"{len(refusals)} of the tasks could not be changed, so none "
                "of them were."
            ),
            "refusals": [refusal.model_dump(mode="json") for refusal in refusals],
        },
    )


@router.post("/bulk", response_model=BulkResult)
def bulk_update_tasks(
    *, session: SessionDep, current_user: CurrentUser, changes: TaskBulkUpdate
) -> Any:
    """
    Apply one set of changes to many tasks (semaputnik/taskly#66).

    Human-only, deliberately: a batch gives an integration far more leverage
    than the per-task endpoint it already has, and this product chooses a
    structural impossibility over a permission wherever the choice exists
    (semaputnik/taskly#7). Opening it to bot users would be its own decision.

    All-or-nothing: every task is checked before any of them is written, so a
    selection that cannot be changed whole is not changed at all.
    """
    caller = Caller(owner_id=current_user.id)
    resolved, refusals = access.get_tasks(
        session, caller, changes.task_ids, TaskAction.UPDATE
    )
    selected = [each.task for each in resolved]

    destination = None
    if "project_id" in changes.model_fields_set:
        if changes.project_id is None:
            raise HTTPException(
                status_code=400, detail="A task must belong to a project"
            )
        destination = access.get_project(
            session, caller, changes.project_id, TaskAction.UPDATE
        )
    moving = destination is not None

    for task in selected:
        if moving and task.parent_id is not None:
            refusals.append(
                TaskRefusal(
                    task_id=task.id,
                    code="subtask_follows_parent",
                    message=(
                        "A subtask follows the project of the task at the top "
                        "of its tree."
                    ),
                )
            )
            continue
        if (
            changes.status is TaskStatus.DONE
            and changes.subtasks is None
            and crud.has_open_subtasks(session=session, task=task)
        ):
            refusals.append(
                TaskRefusal(
                    task_id=task.id,
                    code=OPEN_SUBTASKS_CODE,
                    message=(
                        f"“{task.title}” has open subtasks. Say whether they "
                        "are done too."
                    ),
                )
            )
            continue
        if (
            changes.status is not None
            and changes.status is not TaskStatus.DONE
            and task.status is TaskStatus.DONE
            and crud.is_superseded(session=session, task=task)
        ):
            # A later occurrence is already open: reopening this one would
            # leave its series with two (FR-01.16).
            refusals.append(
                TaskRefusal(
                    task_id=task.id,
                    code=OCCURRENCE_SUPERSEDED_CODE,
                    message=(
                        f"“{task.title}” is an earlier occurrence of a "
                        "recurring task. Only the latest occurrence can be "
                        "reopened."
                    ),
                )
            )
            continue
        if "due_date" in changes.model_fields_set and task.series_id is not None:
            # Moving one occurrence of a series asks how far the move reaches
            # (FR-01.17), which is a question for that task's own panel.
            refusals.append(
                TaskRefusal(
                    task_id=task.id,
                    code="task_repeats",
                    message=(
                        f"“{task.title}” repeats. Move its due date from the "
                        "task itself, where the rest of the series can be "
                        "settled."
                    ),
                )
            )
            continue

    if refusals:
        raise _bulk_refusal(refusals)
    if changes.subtasks is not None and changes.status is not TaskStatus.DONE:
        raise HTTPException(
            status_code=400,
            detail="`subtasks` only applies to a request that moves tasks to done",
        )

    assignee = None
    if "assignee_id" in changes.model_fields_set:
        # `bulk_update_tasks` is human-only and is not becoming an operation
        # (#275), so it keeps calling this public helper across the module
        # boundary rather than growing its own copy of the assignee rule.
        assignee = tasks.resolve_task_assignee(session, caller, changes.assignee_id)

    activity.set_batch(
        session,
        ActivityAction.TASKS_BULK_CHANGED,
        [task.id for task in selected],
        {"changes": _batch_summary(changes, destination)},
    )
    crud.bulk_update_tasks(
        session=session, tasks=selected, changes=changes, assignee=assignee
    )
    return BulkResult(updated=len(selected))


def _batch_summary(
    changes: TaskBulkUpdate, destination: Project | None
) -> dict[str, Any]:
    """What the log says a batch did, in the words the reader will see."""
    summary: dict[str, Any] = {}
    fields_set = changes.model_fields_set
    if "status" in fields_set:
        summary["status"] = changes.status
    if "priority" in fields_set:
        summary["priority"] = changes.priority
    if "due_date" in fields_set:
        summary["due_date"] = changes.due_date
    if destination is not None:
        summary["project"] = {"id": str(destination.id), "name": destination.name}
    if changes.add_tags:
        summary["added_tags"] = list(changes.add_tags)
    if changes.remove_tags:
        summary["removed_tags"] = list(changes.remove_tags)
    if "assignee_id" in fields_set:
        summary["assignee_id"] = (
            str(changes.assignee_id) if changes.assignee_id else None
        )
    return summary


@router.post("/bulk-delete", response_model=BulkResult)
def bulk_delete_tasks(
    *, session: SessionDep, current_user: CurrentUser, request: TaskBulkDelete
) -> Any:
    """
    Delete several tasks as one event, restorable as the one act it was
    (FR-01.11, FR-10.4).

    A task with subtasks takes its whole subtree down, so the batch is refused
    until the request says it may — the same confirmation the single-task
    delete asks for (FR-01.12).
    """
    # The archive is refused like every other obstacle: a batch says which
    # tasks stood in the way, rather than stopping at the first one.
    resolved, refusals = access.get_tasks(
        session, Caller(owner_id=current_user.id), request.task_ids, TaskAction.DELETE
    )
    selected = [each.task for each in resolved]
    for task in selected:
        if not request.delete_subtasks and crud.has_subtasks(
            session=session, task=task
        ):
            refusals.append(
                TaskRefusal(
                    task_id=task.id,
                    code=HAS_SUBTASKS_CODE,
                    message=(
                        f"“{task.title}” has subtasks, which would be deleted with it."
                    ),
                )
            )

    if refusals:
        raise _bulk_refusal(refusals)

    deletion_id = deletions.delete_tasks(session, selected)
    return BulkResult(deleted=len(deletions.marked_task_ids(session, deletion_id)))


@router.get("/{task_id}", response_model=TaskPublic)
def read_task(*, session: SessionDep, caller: CallerDep, task_id: uuid.UUID) -> Any:
    """
    Retrieve a single task.
    """
    resolved = access.get_task(session, caller, task_id, TaskAction.READ)
    [public] = task_publics(
        session, [resolved.task], projects={task_id: resolved.project.id}
    )
    return public


@router.patch("/{task_id}", response_model=TaskPublic)
def update_task(
    *,
    session: SessionDep,
    caller: CallerDep,
    task_id: uuid.UUID,
    task_in: TaskUpdate,
) -> Any:
    """
    Update a task: its fields, status, assignee, or project.

    Every rule is `app.tasks.update`'s own (#275, #282): the due-date scope,
    the superseded-occurrence refusal, the subtask-project rule, the
    assignee rules, tags replacing wholesale, and delegating whole to
    `app.tasks.complete` when the request moves `status` to `done` — this
    route keeps only binding the request and shaping the response.

    Moving between open statuses never touches the subtasks. Handing finished
    work over: a bot user that has done a task sets its status to `review`
    and, by convention, assigns it to the owner (`assignee_id` set to the
    owner's id) in the same request. The two are independent — nothing
    assigns a task to the owner because it entered review, and a task left
    assigned to the bot stays the bot's: its line names the bot rather than
    reading as handed over to the owner (FR-01.4a, FR-06.13).

    Moving the due date of an open occurrence needs `due_date_scope` to say
    whether the rest of the series moves with it.

    A bot user needs the task in its scope and, to move it, the destination
    too (FR-08.8). It applies and removes its owner's tags freely, and needs
    the permission to create tags for a name that is not one yet (FR-08.9).
    """
    result = tasks.update(session, caller, task_id, task_in)
    if isinstance(result, tasks.CompleteResult):
        [public] = task_publics(session, [result.task])
        return public

    # The recurrence `update` already read is still the task's unless this
    # request set a new one, which is read back as stored.
    [public] = task_publics(
        session,
        [result.task],
        projects={result.task.id: result.project.id},
        recurrences={}
        if "recurrence" in task_in.model_fields_set
        else {result.task.id: result.recurrence},
    )
    return public


@router.delete("/{task_id}")
def delete_task(
    *,
    session: SessionDep,
    caller: CallerDep,
    task_id: uuid.UUID,
    delete_subtasks: bool = False,
) -> Message:
    """
    Delete a task, and its subtasks with it.

    Every rule is `app.tasks.delete`'s own (#275, #282): the rows are marked
    deleted rather than removed, so the deletion can be reversed from the
    activity log later (FR-01.8), and a task that still has subtasks is
    refused until `delete_subtasks` confirms the cascade (FR-01.11,
    FR-01.12). This route keeps only binding the request and shaping the
    response.
    """
    tasks.delete(session, caller, task_id, delete_subtasks=delete_subtasks)
    return Message(message="Task deleted successfully")
