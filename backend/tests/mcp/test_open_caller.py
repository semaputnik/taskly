"""
`app.mcp.conventions.open_caller` (#368): the one home of the rule that a
domain `Refusal` reaches an MCP client as a `ToolError` carrying the
refusal's own sentence. A tool body raises the domain's `Refusal` as it is;
the shell every tool runs its body inside converts it, so no body can forget
to, and a body called directly still raises the `Refusal` itself.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import Context
from sqlmodel import Session

from app.api.deps import Caller
from app.mcp.conventions import open_caller
from app.mcp.server import mcp_server
from app.mcp.tools.get_task import get_task_body
from app.refusals import Refusal, RefusalCode
from tests.utils.accounts import (
    archive_project,
    create_project,
    create_task_record,
    create_user_headers,
)
from tests.utils.mcp import ToolError as ProtocolToolError
from tests.utils.mcp import bot_headers, call_tool
from tests.utils.mcp_body import caller_for

_SENTENCE = "That project is archived; restore it to work in it again."


def _refusing_body(session: Session, caller: Caller) -> dict[str, Any]:
    """A tool body the way every real one is written: it raises the domain's `Refusal` and converts nothing."""
    del session, caller
    raise Refusal(RefusalCode.PROJECT_ARCHIVED, 409, _SENTENCE)


def refuses_for_test(ctx: Context) -> dict[str, Any]:
    """A test-only tool: its body raises a domain `Refusal` inside the shell."""
    with open_caller(ctx) as (session, caller):
        return _refusing_body(session, caller)


@pytest.fixture
def refusing_tool() -> Iterator[str]:
    """`refuses_for_test`, registered on the real server for one test only."""
    name = refuses_for_test.__name__
    mcp_server.add_tool(refuses_for_test, name=name)
    yield name
    mcp_server.remove_tool(name)


def test_a_refusal_from_a_body_reaches_the_client_as_its_own_sentence(
    client: TestClient, db: Session, refusing_tool: str
) -> None:
    owner = create_user_headers(client, db)
    headers = bot_headers(client, owner)

    with pytest.raises(ProtocolToolError) as exc_info:
        call_tool(client, headers, refusing_tool)
    # The SDK prefixes every tool failure with "Error executing tool <name>: "
    # (`test_transport.py` pins that); what follows it is the refusal itself.
    assert exc_info.value.message == (
        f"Error executing tool {refusing_tool}: project_archived: {_SENTENCE}"
    )


def test_a_body_called_directly_still_raises_the_refusal(
    client: TestClient, db: Session
) -> None:
    owner = create_user_headers(client, db)
    project_id = create_project(client, owner, name="Shelved")
    task = create_task_record(client, owner, "Task", project_id=project_id)
    caller = caller_for(db, bot_headers(client, owner, project_ids=[project_id]))
    r = archive_project(client, owner, project_id)
    assert r.status_code == 200, r.text

    with pytest.raises(Refusal) as exc_info:
        get_task_body(db, caller, task_id=task["id"])
    assert exc_info.value.code is RefusalCode.PROJECT_ARCHIVED
