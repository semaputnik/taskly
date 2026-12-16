# A plan is not a deadline

A task had one date, its due date, and the owner used it for two things: the
hard deadline the work must be done by, and the day they meant to do it.
Planning a task for Thursday meant moving its deadline, so a real deadline
could not be told from a plan, a slipped plan looked like a moved deadline,
and the day page called a task "Overdue" when only a plan had been missed.

## Decision

**A task has two independent dates.** The **due date** keeps its name and
meaning and is now explicitly the hard deadline. The **scheduled date** is
new: the day the task is planned to be worked on. Both are optional and date
only. Setting, moving or clearing one never touches the other, and neither is
checked against the other or against a parent's: scheduling a task after its
due date is allowed, because planning to be late is a choice the owner can
make knowingly. "Overdue" still means the due date has passed; a passed
scheduled date is never called overdue.

**Existing due dates are deliberately not migrated.** The migration adds the
column and nothing else: every task starts with no scheduled date and keeps
its due date. Copying each due date into the scheduled date was the
alternative, and it was turned down: Taskly cannot tell which of today's due
dates are deadlines and which are plans, and guessing would silently
reinterpret what the owner wrote. The owner schedules by hand, the tasks they
want planned, and the "Not scheduled" filter (#363) is the tool for that
first pass.

**Recurrence stays anchored to the due date.** A series' schedule and
`due_date_scope` (FR-01.17 to FR-01.19) are about the due date only, so
changing an occurrence's scheduled date is a plain edit with no scope
question. The next occurrence, and each subtask copied with it, starts with
no scheduled date whatever the done one had: a plan is made per occurrence
and never carried over.

## Consequences

**Right after release the day page is fed by due dates alone**, until the
owner starts scheduling. That is why due dates keep feeding its Today and
Next 3 days bands as well (#364).

**The REST API's `due_date` keeps its name and meaning**, so existing
integrations and bot users are unaffected; `scheduled_date` sits beside it on
create, update, read and the batch endpoint, under the same grants and scope
as any other task write.
