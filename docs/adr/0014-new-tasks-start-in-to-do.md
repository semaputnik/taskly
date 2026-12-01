# New tasks start in To do

> Supersedes one paragraph of ADR-0008, "Backlog is the default, and
> recurring work skips it". The rest of ADR-0008 holds unchanged.

ADR-0008 made Backlog the default so that To do would be a decision rather
than a default: every captured task waited in Backlog until the owner moved
it on the Tasks page. In use, that made every captured task a second
decision. What the owner writes down is, nearly always, work they mean to
do; parking something for later is the rare act, and the default was asking
for the common one every time.

## Decision

**A task created without a status starts in To do.** That holds for every
way a task is created — the REST API, the capture line and the full draft in
the interface, MCP's `create_task`, and a subtask, which takes no status from
its parent. Backlog stays one of the six statuses (ADR-0008) and means what
it meant; a task is only there because someone moved it there or created it
there by naming `backlog`. The default ADR-0005's amendment lists for a
title-alone task is therefore To do, not Backlog.

**The next occurrence of a recurring task and an undone completion still go
to To do**, as before. They no longer differ from a new task, so the
exception ADR-0008 had to explain is gone rather than reversed.

**The default lives in the application, not the database.**
`TaskCreate.status`, the `Task.status` field default, and MCP's fallback
name `todo`; the migration that introduced the column dropped its
server-side default in the same step, so there is none to change and no
migration. Existing tasks in Backlog stay where they are: the change is
about where a new task lands, not a judgement on the ones already parked.

## Consequences

**A task the owner creates for a bot user is ready for it at once.** Ready
(FR-11.4) is coming to be in To do with that bot user as assignee, "created
so" included. Under ADR-0008 such a task started in Backlog and told the bot
nothing until someone moved it; now naming no status is creating it in To
do, and the task webhook is called on creation. That is the definition
working as written, not a side effect to suppress: the owner who assigns new
work to a bot and does not park it means the bot to start. Creating it with
`status: backlog` is how to assign without starting it.

**Tests that leaned on the default to mean "not ready" or "left alone" now
say Backlog explicitly**, so they keep testing what they were written for
rather than passing because the default happened to differ from To do.
