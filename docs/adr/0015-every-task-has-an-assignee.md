# Every task has an assignee

> Reverses FR-01.6's "a task can have no assignee". ADR-0008's hand-over (a
> bot user moves finished work to Review and assigns it to the user) holds
> unchanged; it simply has no third state to fall back to.

A task used to have at most one assignee: the user, one of their bot users,
or nobody. In use, nobody was not a choice anyone made. Tasks landed
unassigned because the capture line, the REST API and MCP all defaulted to
it, and an unassigned task was missing from every view narrowed to the user —
My work and the "assigned to me" filter — although it was, in fact, the
user's work.

## Decision

**Every task has exactly one assignee: the user or one of their bot users.**
The database holds it with a check that exactly one of `assignee_id` and
`assignee_bot_user_id` is set.

**A task created without an assignee is the user's**, whoever creates it: the
user, a bot user over REST, MCP's `create_task`, or a subtask (which takes no
assignee from its parent). A bot user that files work without naming an
assignee files it for the user; to take the work on, it names itself.
Recurring occurrences keep carrying their predecessor's assignee, as before.

**The assignee can be changed but not removed.** `assignee_id: null` on a
task update or a batch update is refused with a 422; MCP's `update_task` no
longer lists `assignee` among the fields `clear` can empty. The `unassigned`
filter of the task list and `search_tasks`' `nobody` are gone: there is
nothing for them to find.

**A deleted bot user keeps its tasks** (FR-08.21) and they can still be
reassigned to the user or another bot user. The assignee keys therefore stop
being `ON DELETE SET NULL`, which would now break the check; nothing
hard-deletes a bot user except its user's own deletion, which takes the tasks
with it.

**Existing tasks are put on their user** by the migration, soft-deleted ones
included, so restoring a task never brings an unassigned one back. The
migration writes no activity entries, and it cannot be undone: once every
task has an assignee there is no telling which ones had none.

## Consequences

**"An assignee is removed" is no longer a live event.** The log keeps the
entries written before this and reads them as before; no change produces a
new one.

**The web interface followed separately** (#352): the Unassigned choice is
gone from the draft, the picker and the filters. A new draft starts on the
user, a draft kept in the browser from before that still says "unassigned"
comes back on the user, and an old task-list link asking for unassigned tasks
drops that filter.
