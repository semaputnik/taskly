"""
What a test may leave behind, and what it may not.

There is one database and one `db` session for the whole run (it is
session-scoped for speed), and the run ends by deleting every user, which
takes everything they own with them. So:

- A test MAY leave rows behind: users and everything under them. Nothing has
  to be cleaned by hand; the final `delete(User)` does it.
- A test MAY NOT leave state that changes what a later test sees. Two kinds
  did, and `reset_what_leaks` below now removes them after every test, so no
  test has to remember:
  - anything on the shared session itself: the activity actor that
    `activity.set_actor`/`set_bot_actor` keep in `session.info` (nothing in
    the app clears it), an unfinished or failed transaction, objects it holds;
  - outbox rows still waiting: a webhook delivery or a Paperless hand-over
    staged and never drained. A delivery pass claims whatever is due
    process-wide, so one left over is found by an unrelated test.
- A test must not rely on the order of files: `--shuffle-files=<seed>` runs
  them in a random order (tests within a file keep theirs).

See `tests/test_test_session.py` for the proofs (#288).
"""

import ipaddress
import random
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, delete

from app.api.deps import get_attachment_storage
from app.core import outbound
from app.core.config import settings
from app.core.db import engine
from app.main import app
from app.models import DeliveryState, PaperlessHandover, User, WebhookDelivery
from tests.utils.storage import InMemoryAttachmentStorage
from tests.utils.user import authentication_token_from_email


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shuffle-files",
        metavar="SEED",
        default=None,
        help="Run the test files in a random order seeded by SEED, keeping "
        "each file's own order: proof that no file depends on another.",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    seed = config.getoption("--shuffle-files")
    if seed is None:
        return
    files: dict[str, list[pytest.Item]] = {}
    for item in items:
        files.setdefault(item.nodeid.split("::")[0], []).append(item)
    order = list(files)
    random.Random(seed).shuffle(order)
    items[:] = [item for path in order for item in files[path]]


def pytest_report_header(config: pytest.Config) -> str | None:
    seed = config.getoption("--shuffle-files")
    return None if seed is None else f"test files shuffled with seed {seed}"


def refuse_unless_test_database() -> None:
    """
    End the whole run unless the engine points at the test database. The run
    deletes every user when it ends; `scripts/test.sh` is what points the
    engine at the test database, and run without it, the suite would empty
    the development one instead. The check is here rather than in the script
    because the script is the thing that gets skipped.
    """
    if engine.url.database != settings.TEST_DB_NAME:
        pytest.exit(
            f"Refusing to run: the tests delete every user, and this session "
            f"is pointed at “{engine.url.database}” rather than at "
            f"“{settings.TEST_DB_NAME}”. Run `bash scripts/test.sh`.",
            returncode=1,
        )


@pytest.fixture(scope="session", autouse=True)
def db() -> Generator[Session]:
    # This fixture deletes every user when the session ends, and a user takes
    # their projects, tasks, tags and bot users with them.
    refuse_unless_test_database()
    with Session(engine) as session:
        yield session
        statement = delete(User)
        session.execute(statement)
        session.commit()


@pytest.fixture(autouse=True)
def reset_what_leaks(db: Session) -> Generator[None]:
    """
    After every test, take away what would otherwise reach the next one (see
    the top of this file). It runs at teardown, not setup: the next file's
    module fixtures write through `db` before any test's own setup runs.
    """
    yield
    # Closing rolls back whatever the test left open or broken and lets go of
    # every object; the session stays usable. `info` goes with it, the
    # activity actor included.
    db.close()
    db.info.clear()
    # After the close, so a row lock the test still held cannot block this.
    with engine.begin() as connection:
        for outbox in (WebhookDelivery, PaperlessHandover):
            connection.execute(
                delete(outbox).where(col(outbox.state) == DeliveryState.PENDING.value)
            )


@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def superuser_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.FIRST_SUPERUSER, db=db, is_superuser=True
    )


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )


@pytest.fixture(autouse=True)
def public_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Every host name resolves to one public address, so no test needs a network
    to set a webhook. An address given as a number is its own answer, and a
    test that needs a name to resolve elsewhere patches `resolve_host` again.
    """

    def resolve(host: str) -> list[str]:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return ["93.184.216.34"]
        return [host]

    monkeypatch.setattr(outbound, "resolve_host", resolve)


@pytest.fixture(autouse=True)
def storage() -> Generator[InMemoryAttachmentStorage]:
    """Attachments go to memory, never to a disk; the test can look inside."""
    fake_storage = InMemoryAttachmentStorage()
    app.dependency_overrides[get_attachment_storage] = lambda: fake_storage
    yield fake_storage
    app.dependency_overrides.pop(get_attachment_storage, None)
