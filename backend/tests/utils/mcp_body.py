"""
Calling an MCP tool's body directly (#302): the "half adapter" the issue
describes, alongside the decorated tool function itself — a session and a
`Caller`, with no protocol in between.

Fixtures are still built through the REST API (`tests.utils.accounts`), the
same way every other test here builds them: that scaffolding was never the
cost the ticket is about. What a body-level test skips is the three-request
handshake (`initialize`, `notifications/initialized`, `tools/call`)
`tests.utils.mcp.call_tool` drives for a protocol test — `caller_for` turns a
bot user's token into the exact `Caller` a tool's own `open_caller` would
have resolved, through the same `get_mcp_caller` (ADR-0012), in one direct
call. `bot_caller` does both steps a body-level test starts with: a new bot
user's headers, and the `Caller` they resolve to.

`refusal_message` is how a test reads a refusal off a directly called body:
since #368 a body lets a domain `Refusal` through as it is (the shell,
`app.mcp.conventions.open_caller`, converts it for a client), while an
inline `refuse(...)` still raises `ToolError` — the helper accepts either and
hands back the one sentence a client would have read, code first.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from sqlmodel import Session

from app.api.deps import Caller, get_mcp_caller
from app.mcp.conventions import refusal
from app.refusals import Refusal
from tests.utils.mcp import bot_headers


def caller_for(session: Session, headers: dict[str, str]) -> Caller:
    """
    The `Caller` a bot user's own headers (`tests.utils.mcp.bot_headers`, or
    `tests.utils.accounts.token_headers`) resolve to — read straight off the
    bearer token, the same way a tool's own `open_caller` reads it from the
    MCP request, minus the request.
    """
    token = headers["Authorization"].removeprefix("Bearer ")
    return get_mcp_caller(session, token)


def bot_caller(
    client: TestClient,
    session: Session,
    owner: dict[str, str],
    *,
    project_ids: list[str] | None = None,
    permissions: dict[str, bool] | None = None,
    name: str = "Agent",
) -> tuple[dict[str, str], Caller]:
    """
    A new bot user (`tests.utils.mcp.bot_headers`, with the same arguments)
    as both things a body-level test needs: its headers, for the REST or MCP
    requests a test also sends as the bot, and the `Caller` they resolve to
    (`caller_for`), for calling a tool body directly.
    """
    headers = bot_headers(
        client, owner, project_ids=project_ids, permissions=permissions, name=name
    )
    return headers, caller_for(session, headers)


def refusal_message[**P](
    body: Callable[P, object], /, *args: P.args, **kwargs: P.kwargs
) -> str:
    """
    Call `body(*args, **kwargs)`, expect it to refuse, and return the refusal
    as an MCP client reads it (`"<code>: <sentence>"`): a domain `Refusal`
    read through `app.mcp.conventions.refusal`, the same conversion the shell
    applies, or the text of a `ToolError` an inline `refuse(...)` raised.
    `body` is positional-only, so a tool argument named `body` passes through.
    """
    with pytest.raises((Refusal, ToolError)) as exc_info:
        body(*args, **kwargs)
    exc = exc_info.value
    return str(refusal(exc) if isinstance(exc, Refusal) else exc)
