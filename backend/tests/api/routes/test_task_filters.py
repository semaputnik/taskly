import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.utils.accounts import (
    ALL_PERMISSIONS,
    create_bot_user,
    create_project,
    create_task_record,
    issue_bot_headers,
    my_id,
)
from tests.utils.user import new_user_headers

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)
TOMORROW = TODAY + timedelta(days=1)
NEXT_WEEK = TODAY + timedelta(days=7)


def _titles(client: TestClient, headers: dict[str, str], **query: object) -> list[str]:
    r = client.get(f"{settings.API_V1_STR}/tasks/", headers=headers, params=query)
    assert r.status_code == 200, r.text
    return [task["title"] for task in r.json()["data"]]


def test_filter_by_project_includes_subtasks_of_that_project(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    work_id = create_project(client, headers, "Work")

    root = create_task_record(client, headers, "At work", project_id=work_id)
    # A subtask stores no project of its own: it has to be found through its
    # root ancestor.
    create_task_record(client, headers, "Under it", parent_id=root["id"])
    create_task_record(client, headers, "In the Inbox")

    assert sorted(_titles(client, headers, project_id=work_id)) == [
        "At work",
        "Under it",
    ]


def test_filter_by_another_users_project_is_refused(
    client: TestClient, db: Session
) -> None:
    headers_a = new_user_headers(client, db)
    headers_b = new_user_headers(client, db)
    project_id = create_project(client, headers_b, "B's project")

    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers_a,
        params={"project_id": project_id},
    )
    assert r.status_code == 404


def test_filter_by_assignee(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)
    user_id = my_id(client, headers)
    bot = create_bot_user(client, headers, project_ids=[], permissions={})

    create_task_record(client, headers, "Mine", assignee_id=user_id)
    create_task_record(client, headers, "Mine by default")
    create_task_record(client, headers, "The bot's", assignee_id=bot["id"])

    assert sorted(_titles(client, headers, assignee_id=user_id)) == [
        "Mine",
        "Mine by default",
    ]
    assert _titles(client, headers, assignee_id=bot["id"]) == ["The bot's"]


def test_the_unassigned_filter_is_gone(client: TestClient) -> None:
    """
    Every task has an assignee (ADR-0015), so there is no "nobody" to ask
    for: the task list no longer takes the parameter.
    """
    r = client.get(f"{settings.API_V1_STR}/openapi.json")
    parameters = r.json()["paths"][f"{settings.API_V1_STR}/tasks/"]["get"]["parameters"]
    assert "unassigned" not in {parameter["name"] for parameter in parameters}


def test_filter_by_being_on_a_bot_user(client: TestClient, db: Session) -> None:
    """
    "On bot users" is one question across all of them, so a list can count the
    work that is on its owner's integrations without asking after each.
    """
    headers = new_user_headers(client, db)
    user_id = my_id(client, headers)
    project_id = create_project(client, headers)
    first = create_bot_user(
        client,
        headers,
        project_ids=[project_id],
        permissions=ALL_PERMISSIONS,
        name="first-bot",
    )
    second = create_bot_user(
        client,
        headers,
        project_ids=[project_id],
        permissions=ALL_PERMISSIONS,
        name="second-bot",
    )

    create_task_record(client, headers, "Mine", assignee_id=user_id)
    create_task_record(client, headers, "On first", assignee_id=first["id"])
    create_task_record(client, headers, "On second", assignee_id=second["id"])

    assert sorted(_titles(client, headers, assigned_to_bots=True)) == [
        "On first",
        "On second",
    ]


def test_filter_by_tag(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Tagged", tags=["urgent", "home"])
    create_task_record(client, headers, "Also tagged", tags=["home"])
    create_task_record(client, headers, "Untagged")

    assert _titles(client, headers, tag="urgent") == ["Tagged"]
    assert sorted(_titles(client, headers, tag="home")) == ["Also tagged", "Tagged"]
    assert _titles(client, headers, tag="nobody-uses-this") == []


def test_a_tag_filter_does_not_reach_another_users_tasks(
    client: TestClient, db: Session
) -> None:
    headers_a = new_user_headers(client, db)
    headers_b = new_user_headers(client, db)

    create_task_record(client, headers_a, "A's tagged task", tags=["shared-name"])
    create_task_record(client, headers_b, "B's tagged task", tags=["shared-name"])

    assert _titles(client, headers_b, tag="shared-name") == ["B's tagged task"]


def test_filter_by_priority_treats_unset_as_p4(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Top", priority="P1")
    create_task_record(client, headers, "Bottom", priority="P4")
    create_task_record(client, headers, "Unset")

    assert _titles(client, headers, priority="P1") == ["Top"]
    # Unset behaves as P4 everywhere else, so it has to answer to a P4 filter.
    assert sorted(_titles(client, headers, priority="P4")) == ["Bottom", "Unset"]


OPEN = ["backlog", "todo", "in_progress", "review", "waiting"]


def test_filter_by_one_or_more_statuses(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)
    for title, status in (
        ("Noted", "backlog"),
        ("Planned", "todo"),
        ("Started", "in_progress"),
        ("Handed over", "review"),
        ("Parked", "waiting"),
        ("Finished", "done"),
    ):
        task = create_task_record(client, headers, title)
        r = client.patch(
            f"{settings.API_V1_STR}/tasks/{task['id']}",
            headers=headers,
            json={"status": status},
        )
        assert r.status_code == 200, r.text

    assert _titles(client, headers, status="done") == ["Finished"]
    assert _titles(client, headers, status="waiting") == ["Parked"]
    assert sorted(_titles(client, headers, status=["todo", "in_progress"])) == [
        "Planned",
        "Started",
    ]
    assert _titles(client, headers, status="review") == ["Handed over"]
    assert sorted(_titles(client, headers, status=OPEN)) == [
        "Handed over",
        "Noted",
        "Parked",
        "Planned",
        "Started",
    ]
    # No status asked for is every status.
    assert len(_titles(client, headers)) == 6


def test_an_unknown_status_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)
    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers,
        params={"status": "completed"},
    )
    assert r.status_code == 422


def test_filter_by_a_due_date_range(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Yesterday", due_date=str(YESTERDAY))
    create_task_record(client, headers, "Today", due_date=str(TODAY))
    create_task_record(client, headers, "Next week", due_date=str(NEXT_WEEK))
    create_task_record(client, headers, "Someday")

    # The range takes both ends with it.
    assert sorted(_titles(client, headers, due_from=str(TODAY), due_to=str(TODAY))) == [
        "Today"
    ]
    assert sorted(
        _titles(client, headers, due_from=str(YESTERDAY), due_to=str(TODAY))
    ) == ["Today", "Yesterday"]
    assert _titles(client, headers, due_to=str(YESTERDAY)) == ["Yesterday"]


def test_filter_for_overdue_tasks(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Late", due_date=str(YESTERDAY))
    create_task_record(client, headers, "Due tomorrow", due_date=str(TOMORROW))
    create_task_record(client, headers, "No due date")
    done = create_task_record(client, headers, "Late but done", due_date=str(YESTERDAY))
    client.patch(
        f"{settings.API_V1_STR}/tasks/{done['id']}",
        headers=headers,
        json={"status": "done"},
    )

    parked = create_task_record(
        client, headers, "Late and waiting", due_date=str(YESTERDAY)
    )
    client.patch(
        f"{settings.API_V1_STR}/tasks/{parked['id']}",
        headers=headers,
        json={"status": "waiting"},
    )

    # Overdue is open work past its date: a done task is never late, and a
    # waiting one still is. Which open statuses to show is the status filter's
    # call.
    assert sorted(_titles(client, headers, overdue=True)) == [
        "Late",
        "Late and waiting",
    ]
    assert _titles(client, headers, overdue=True, status="waiting") == [
        "Late and waiting"
    ]


def test_filters_combine_with_and(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)
    work_id = create_project(client, headers, "Work")

    wanted = create_task_record(
        client,
        headers,
        "All three",
        project_id=work_id,
        tags=["urgent"],
        due_date=str(TOMORROW),
    )
    # Each of these matches two of the three filters and must still be left out.
    create_task_record(
        client, headers, "Wrong project", tags=["urgent"], due_date=str(TOMORROW)
    )
    create_task_record(
        client, headers, "Wrong tag", project_id=work_id, due_date=str(TOMORROW)
    )
    create_task_record(
        client, headers, "Wrong date", project_id=work_id, tags=["urgent"]
    )

    titles = _titles(
        client,
        headers,
        project_id=work_id,
        tag="urgent",
        due_from=str(TODAY),
        due_to=str(NEXT_WEEK),
    )
    assert titles == [wanted["title"]]


def test_sort_by_due_date_both_ways(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Later", due_date=str(NEXT_WEEK))
    create_task_record(client, headers, "Sooner", due_date=str(TODAY))
    create_task_record(client, headers, "Whenever")

    # No due date is not a date at either end: those tasks go last either way.
    assert _titles(client, headers, sort="due_date") == [
        "Sooner",
        "Later",
        "Whenever",
    ]
    assert _titles(client, headers, sort="due_date", order="desc") == [
        "Later",
        "Sooner",
        "Whenever",
    ]


def test_sort_by_priority_both_ways(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Middle", priority="P2")
    create_task_record(client, headers, "Unset")
    create_task_record(client, headers, "Top", priority="P1")

    assert _titles(client, headers, sort="priority") == ["Top", "Middle", "Unset"]
    assert _titles(client, headers, sort="priority", order="desc") == [
        "Unset",
        "Middle",
        "Top",
    ]


def test_sort_by_creation_date_is_newest_first(client: TestClient, db: Session) -> None:
    """
    Each order has a natural direction, and for the created order it is
    newest first: asking for it without naming a direction means what a
    person would expect it to mean.
    """
    headers = new_user_headers(client, db)
    for title in ("Oldest", "Middle", "Newest"):
        create_task_record(client, headers, title)

    assert _titles(client, headers, sort="created_at") == [
        "Newest",
        "Middle",
        "Oldest",
    ]
    assert _titles(client, headers, sort="created_at", order="asc") == [
        "Oldest",
        "Middle",
        "Newest",
    ]


def test_the_default_order_is_newest_filed_first(
    client: TestClient, db: Session
) -> None:
    """
    A request that names no sort gets the created order's natural direction,
    so the list a person opens is the newest work first rather than the most
    pressing (FR-06.4). Priority is still one request away.
    """
    headers = new_user_headers(client, db)
    create_task_record(client, headers, "Old and urgent", priority="P1")
    create_task_record(client, headers, "Middle")
    create_task_record(client, headers, "New and idle", priority="P4")

    assert _titles(client, headers) == ["New and idle", "Middle", "Old and urgent"]
    assert _titles(client, headers, sort="priority")[0] == "Old and urgent"


def test_the_other_orders_keep_the_direction_they_always_had(
    client: TestClient, db: Session
) -> None:
    """
    Due date and priority still lead with soonest and P1 when no direction
    is named, so URLs written before the created order keep their meaning.
    """
    headers = new_user_headers(client, db)
    create_task_record(
        client, headers, "Later", due_date=str(TODAY + timedelta(days=2))
    )
    create_task_record(client, headers, "Sooner", due_date=str(TODAY))
    create_task_record(client, headers, "Low", priority="P3")
    create_task_record(client, headers, "High", priority="P1")

    assert _titles(client, headers, sort="due_date")[:2] == ["Sooner", "Later"]
    assert _titles(client, headers, sort="priority")[:1] == ["High"]


def test_the_created_order_pages_without_repeating_or_skipping(
    client: TestClient, db: Session
) -> None:
    """
    Creation timestamps can tie, so the order needs a tiebreak of its own:
    without one, two pages of the same list can show the same task twice and
    never show another.
    """
    headers = new_user_headers(client, db)
    for n in range(6):
        create_task_record(client, headers, f"T{n}")

    seen: list[str] = []
    for skip in (0, 2, 4):
        r = client.get(
            f"{settings.API_V1_STR}/tasks/",
            headers=headers,
            params={"sort": "created_at", "skip": skip, "limit": 2},
        )
        assert r.status_code == 200, r.text
        seen += [task["title"] for task in r.json()["data"]]

    assert sorted(seen) == [f"T{n}" for n in range(6)]


def test_sorting_and_filtering_work_together_with_pagination(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)

    for day, title in enumerate(["First", "Second", "Third"]):
        create_task_record(
            client,
            headers,
            title,
            tags=["paged"],
            due_date=str(TODAY + timedelta(days=day)),
        )
    create_task_record(client, headers, "Not in the filter")

    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers,
        params={"tag": "paged", "sort": "due_date", "skip": 1, "limit": 1},
    )
    assert r.status_code == 200
    # The count is what the filter matches, not what the page holds.
    assert r.json()["count"] == 3
    assert [task["title"] for task in r.json()["data"]] == ["Second"]


def test_deleted_tasks_never_show_up_in_a_filtered_list(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    doomed = create_task_record(
        client, headers, "Doomed", tags=["urgent"], priority="P1"
    )
    create_task_record(client, headers, "Survivor", tags=["urgent"], priority="P1")

    client.delete(f"{settings.API_V1_STR}/tasks/{doomed['id']}", headers=headers)

    assert _titles(client, headers, tag="urgent") == ["Survivor"]
    assert _titles(client, headers, priority="P1") == ["Survivor"]
    assert _titles(client, headers, sort="priority") == ["Survivor"]


def test_nonsense_paging_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    for params in ({"limit": -1}, {"skip": -1}, {"limit": 0}):
        r = client.get(f"{settings.API_V1_STR}/tasks/", headers=headers, params=params)
        assert r.status_code == 422, params


def test_an_unknown_sort_field_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    r = client.get(
        f"{settings.API_V1_STR}/tasks/", headers=headers, params={"sort": "title"}
    )
    assert r.status_code == 422


def test_filters_do_not_reach_another_users_tasks(
    client: TestClient, db: Session
) -> None:
    headers_a = new_user_headers(client, db)
    headers_b = new_user_headers(client, db)
    create_task_record(client, headers_a, "A's task", priority="P1")

    assert _titles(client, headers_b, priority="P1") == []
    assert _titles(client, headers_b, sort="priority") == []


def test_an_unknown_project_filter_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers,
        params={"project_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404


def test_filter_by_parent_lists_only_its_direct_subtasks(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    root = create_task_record(client, headers, "Root")
    child = create_task_record(client, headers, "Child", parent_id=root["id"])
    create_task_record(client, headers, "Grandchild", parent_id=child["id"])
    create_task_record(client, headers, "Unrelated")

    assert _titles(client, headers, parent_id=root["id"]) == ["Child"]
    assert _titles(client, headers, parent_id=child["id"]) == ["Grandchild"]


def test_filter_by_another_users_task_as_parent_is_refused(
    client: TestClient, db: Session
) -> None:
    headers_a = new_user_headers(client, db)
    headers_b = new_user_headers(client, db)
    parent = create_task_record(client, headers_b, "B's task")
    create_task_record(client, headers_b, "B's subtask", parent_id=parent["id"])

    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers_a,
        params={"parent_id": parent["id"]},
    )
    assert r.status_code == 404


def test_filter_by_title_contains_the_text_in_any_case(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    create_task_record(client, headers, "Renew the Passport")
    create_task_record(client, headers, "passport photos")
    create_task_record(client, headers, "Book flights", description="passport")

    assert sorted(_titles(client, headers, title="PASSPORT")) == [
        "Renew the Passport",
        "passport photos",
    ]
    assert _titles(client, headers, title="visa") == []


def test_filter_by_title_reads_percent_and_underscore_literally(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    create_task_record(client, headers, "Save 50% on rent")
    create_task_record(client, headers, "Save 500 on rent")
    create_task_record(client, headers, "snake_case rename")
    create_task_record(client, headers, "snakeXcase rename")

    assert _titles(client, headers, title="50%") == ["Save 50% on rent"]
    assert _titles(client, headers, title="e_c") == ["snake_case rename"]


def test_filter_by_title_combines_with_the_other_filters(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    work_id = create_project(client, headers, "Work")
    create_task_record(client, headers, "Plan the launch", project_id=work_id)
    create_task_record(client, headers, "Plan the move")
    create_task_record(client, headers, "Plan done", status="done")

    assert sorted(_titles(client, headers, title="plan")) == [
        "Plan done",
        "Plan the launch",
        "Plan the move",
    ]
    assert _titles(client, headers, title="plan", project_id=work_id) == [
        "Plan the launch"
    ]
    assert sorted(
        _titles(client, headers, title="plan", status=["backlog", "todo"])
    ) == ["Plan the launch", "Plan the move"]


def test_filter_by_title_is_scoped_to_the_owner(
    client: TestClient, db: Session
) -> None:
    headers_a = new_user_headers(client, db)
    headers_b = new_user_headers(client, db)
    create_task_record(client, headers_a, "Shared words")
    create_task_record(client, headers_b, "Shared words too")

    assert _titles(client, headers_a, title="shared") == ["Shared words"]


def test_filter_by_title_gives_a_bot_user_only_its_scope(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    in_scope = create_project(client, headers, "In scope")
    out_of_scope = create_project(client, headers, "Out of scope")
    create_task_record(client, headers, "Invoice in scope", project_id=in_scope)
    create_task_record(client, headers, "Invoice out", project_id=out_of_scope)
    bot_headers = issue_bot_headers(
        client, headers, project_ids=[in_scope], permissions=ALL_PERMISSIONS
    )

    assert _titles(client, bot_headers, title="invoice") == ["Invoice in scope"]


def test_filter_by_an_empty_title_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    r = client.get(
        f"{settings.API_V1_STR}/tasks/", headers=headers, params={"title": ""}
    )
    assert r.status_code == 422


def test_filter_by_a_blank_title_is_refused(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    for blank in (" ", "   ", "\t"):
        r = client.get(
            f"{settings.API_V1_STR}/tasks/", headers=headers, params={"title": blank}
        )
        assert r.status_code == 422


def test_filter_by_title_ignores_the_spaces_around_the_text(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    create_task_record(client, headers, "Invoice the client")
    create_task_record(client, headers, "Water the plants")

    assert _titles(client, headers, title="  invoice ") == ["Invoice the client"]


def test_being_on_a_bot_user_and_on_the_owner_at_once_is_refused(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    user_id = my_id(client, headers)

    r = client.get(
        f"{settings.API_V1_STR}/tasks/",
        headers=headers,
        params={"assigned_to_bots": True, "assignee_id": user_id},
    )
    assert r.status_code == 422


def test_being_on_bot_users_and_on_one_of_them_is_allowed(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    project_id = create_project(client, headers, "Work")
    bot = create_bot_user(
        client,
        headers,
        project_ids=[project_id],
        permissions=ALL_PERMISSIONS,
        name="the-bot",
    )
    create_task_record(client, headers, "On the bot", assignee_id=bot["id"])
    create_task_record(client, headers, "Mine")

    assert _titles(client, headers, assigned_to_bots=True, assignee_id=bot["id"]) == [
        "On the bot"
    ]


def test_filter_by_a_scheduled_date_range(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Yesterday", scheduled_date=str(YESTERDAY))
    create_task_record(client, headers, "Today", scheduled_date=str(TODAY))
    create_task_record(client, headers, "Next week", scheduled_date=str(NEXT_WEEK))
    # Due inside the range, but planned for no day: the range is on the plan.
    create_task_record(client, headers, "Not planned", due_date=str(TODAY))

    # The range takes both ends with it.
    assert _titles(
        client, headers, scheduled_from=str(TODAY), scheduled_to=str(TODAY)
    ) == ["Today"]
    assert sorted(
        _titles(client, headers, scheduled_from=str(YESTERDAY), scheduled_to=str(TODAY))
    ) == ["Today", "Yesterday"]
    assert _titles(client, headers, scheduled_to=str(YESTERDAY)) == ["Yesterday"]
    assert sorted(_titles(client, headers, scheduled_from=str(TODAY))) == [
        "Next week",
        "Today",
    ]


def test_filter_for_unscheduled_tasks(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Planned", scheduled_date=str(TODAY))
    create_task_record(client, headers, "Due but not planned", due_date=str(TODAY))
    create_task_record(client, headers, "Nothing at all")

    assert sorted(_titles(client, headers, unscheduled=True)) == [
        "Due but not planned",
        "Nothing at all",
    ]


def test_the_scheduled_date_filters_combine_with_the_others(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    work_id = create_project(client, headers, "Work")

    create_task_record(
        client,
        headers,
        "Planned at work",
        project_id=work_id,
        scheduled_date=str(TODAY),
    )
    create_task_record(client, headers, "Planned elsewhere", scheduled_date=str(TODAY))
    create_task_record(client, headers, "Unplanned at work", project_id=work_id)
    create_task_record(client, headers, "Unplanned elsewhere")
    create_task_record(
        client,
        headers,
        "Unplanned urgent",
        project_id=work_id,
        tags=["urgent"],
    )

    assert _titles(
        client,
        headers,
        project_id=work_id,
        scheduled_from=str(TODAY),
        scheduled_to=str(TODAY),
    ) == ["Planned at work"]
    assert sorted(_titles(client, headers, project_id=work_id, unscheduled=True)) == [
        "Unplanned at work",
        "Unplanned urgent",
    ]
    assert _titles(client, headers, tag="urgent", unscheduled=True) == [
        "Unplanned urgent"
    ]


def test_the_due_date_filters_still_read_the_due_date(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)

    # Each task's plan sits on the other side of the filter from its deadline.
    create_task_record(
        client,
        headers,
        "Late, planned ahead",
        due_date=str(YESTERDAY),
        scheduled_date=str(NEXT_WEEK),
    )
    create_task_record(
        client,
        headers,
        "Due ahead, plan slipped",
        due_date=str(NEXT_WEEK),
        scheduled_date=str(YESTERDAY),
    )

    assert _titles(client, headers, overdue=True) == ["Late, planned ahead"]
    assert _titles(client, headers, due_to=str(YESTERDAY)) == ["Late, planned ahead"]
    assert _titles(client, headers, due_from=str(NEXT_WEEK)) == [
        "Due ahead, plan slipped"
    ]


def test_sort_by_scheduled_date_both_ways(client: TestClient, db: Session) -> None:
    headers = new_user_headers(client, db)

    create_task_record(client, headers, "Later", scheduled_date=str(NEXT_WEEK))
    create_task_record(client, headers, "Unplanned", due_date=str(YESTERDAY))
    create_task_record(client, headers, "Sooner", scheduled_date=str(TODAY))

    # A task with no plan is read after the plan, whichever way it runs.
    assert _titles(client, headers, sort="scheduled_date") == [
        "Sooner",
        "Later",
        "Unplanned",
    ]
    assert _titles(client, headers, sort="scheduled_date", order="asc") == [
        "Sooner",
        "Later",
        "Unplanned",
    ]
    assert _titles(client, headers, sort="scheduled_date", order="desc") == [
        "Later",
        "Sooner",
        "Unplanned",
    ]


def test_the_scheduled_date_filters_give_a_bot_user_only_its_scope(
    client: TestClient, db: Session
) -> None:
    headers = new_user_headers(client, db)
    in_scope = create_project(client, headers, "In scope")
    out_of_scope = create_project(client, headers, "Out of scope")
    create_task_record(
        client, headers, "Planned in", project_id=in_scope, scheduled_date=str(TODAY)
    )
    create_task_record(
        client,
        headers,
        "Planned out",
        project_id=out_of_scope,
        scheduled_date=str(TODAY),
    )
    create_task_record(client, headers, "Unplanned in", project_id=in_scope)
    create_task_record(client, headers, "Unplanned out", project_id=out_of_scope)
    bot_headers = issue_bot_headers(
        client, headers, project_ids=[in_scope], permissions=ALL_PERMISSIONS
    )

    assert _titles(
        client, bot_headers, scheduled_from=str(TODAY), scheduled_to=str(TODAY)
    ) == ["Planned in"]
    assert _titles(client, bot_headers, unscheduled=True) == ["Unplanned in"]
    assert _titles(client, bot_headers, sort="scheduled_date") == [
        "Planned in",
        "Unplanned in",
    ]
