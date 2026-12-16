"""
The test session itself (#288): what one test leaves on the shared `db`
fixture never reaches the next one.

The tests here come in pairs, and the second of each pair is only a proof
because it runs after the first: pytest keeps a file's own order, and the
shuffled run (`--shuffle-files`) moves whole files, never tests within one.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app import activity, crud
from app.core.config import settings
from app.models import (
    BotPermissions,
    BotScope,
    BotUser,
    BotUserCreate,
    DeliveryState,
    PaperlessHandover,
    TaskCreate,
    UserCreate,
    WebhookDelivery,
)
from tests.conftest import refuse_unless_test_database
from tests.utils.accounts import (
    create_project,
    create_task_record,
    create_user_headers,
    create_webhook_bot,
)
from tests.utils.utils import random_email
from tests.utils.webhooks import pending

# --- The activity actor -----------------------------------------------------------


def test_a_test_may_set_an_actor_and_delete_it(db: Session) -> None:
    owner = crud.create_user(session=db, user_create=UserCreate(email=random_email()))
    bot = crud.create_bot_user(
        session=db,
        bot_user_create=BotUserCreate(
            name="Gone soon",
            scope=BotScope(project_ids=[], permissions=BotPermissions()),
        ),
        owner_id=owner.id,
    )
    activity.set_bot_actor(db, bot.id)

    db.delete(db.get_one(BotUser, bot.id))
    db.commit()

    # The actor still names the bot just deleted: that is the leak.
    assert db.get(BotUser, bot.id) is None


def test_a_later_test_writes_through_the_fixture_as_nobody_in_particular(
    db: Session,
) -> None:
    owner = crud.create_user(session=db, user_create=UserCreate(email=random_email()))
    inbox = crud.get_inbox_project(session=db, owner_id=owner.id)

    task = crud.create_task(
        session=db,
        task_create=TaskCreate(title="Written after the actor was deleted"),
        project_id=inbox.id,
        owner_id=owner.id,
        reporter=crud.Reporter(user_id=owner.id),
    )

    assert task.id is not None


# --- Webhook deliveries -----------------------------------------------------------


def test_a_test_may_stage_a_delivery_and_never_drain_it(
    client: TestClient, db: Session
) -> None:
    owner = create_user_headers(client, db)
    project_id = create_project(client, owner)
    bot = create_webhook_bot(client, owner, project_ids=[project_id])

    create_task_record(
        client, owner, "Left waiting", project_id=project_id, assignee_id=bot["id"]
    )

    assert len(pending(db, bot["id"])) == 1


def test_a_later_test_finds_nothing_waiting_in_either_outbox(db: Session) -> None:
    # Process-wide, the way one pass of the delivery loop counts.
    db.expire_all()
    waiting_deliveries = db.exec(
        select(WebhookDelivery).where(
            col(WebhookDelivery.state) == DeliveryState.PENDING.value
        )
    ).all()
    waiting_handovers = db.exec(
        select(PaperlessHandover).where(
            col(PaperlessHandover.state) == DeliveryState.PENDING.value
        )
    ).all()

    assert waiting_deliveries == []
    assert waiting_handovers == []


# --- The guard against the development database -----------------------------------


def test_a_session_pointed_away_from_the_test_database_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TEST_DB_NAME", f"not_{uuid.uuid4().hex}")

    with pytest.raises(pytest.exit.Exception) as refused:
        refuse_unless_test_database()

    assert refused.value.returncode == 1
