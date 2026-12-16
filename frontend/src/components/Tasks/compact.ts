import type { TaskPublic } from "@/client"
import { dateInWords, formatDay } from "@/lib/dates"
import { describeRecurrence } from "./recurrence"

/**
 * The words a task line puts on a task: its meta line, what it says and in
 * what order, with the due day said the way a person says it. Kept apart
 * from the row so the composition can be tested without a renderer.
 */

/**
 * How a due day reads against today: missed, today, within the coming week,
 * or further out. Only a missed day takes the alert colour; today is ink,
 * and both are set a weight up; the rest are muted.
 */
export type DueTone = "late" | "today" | "soon" | "later"

const DAY_MS = 86_400_000

/** The most days a missed due day is counted in; past it the date is said. */
const MAX_DAYS_LATE = 14

/** A `YYYY-MM-DD` day as a local midnight, never as UTC. */
function localDay(day: string): Date {
  const [year, month, date] = day.split("-").map(Number)
  return new Date(year, month - 1, date)
}

/**
 * A due day in words, measured from `today` (both `YYYY-MM-DD`): "Today",
 * "Tomorrow", a weekday within the week, "3 days late" once missed, and a
 * short date past that, with the year only when it is not this one.
 *
 * A missed day is counted in days only up to a fortnight; past that the number
 * is one nobody reads ("9775 days late"), so the date is said instead, in
 * words ("due 3 Feb 2026"), and still in the alert tone.
 * This is the one place the rule is kept: the Today page, the task list, the
 * task column and subtask lines all say a due day through here.
 *
 * A done task's due day is read plainly instead, at every distance. The
 * relative wording and the alert tone both say the same thing — this is still
 * owed — and neither is true of work that is finished. Said of a done task,
 * "3 days late" is also a number that grows for as long as the task is kept.
 */
export function describeDue(
  dueDate: string,
  today: string,
  { done = false }: { done?: boolean } = {},
): { text: string; tone: DueTone } {
  const due = localDay(dueDate)
  const now = localDay(today)

  if (done) return { text: dateInWords(due, now), tone: "later" }

  const days = daysFrom(now, due)

  if (days < -MAX_DAYS_LATE) {
    return { text: `due ${formatDay(dueDate, now)}`, tone: "late" }
  }
  if (days < -1) return { text: `${-days} days late`, tone: "late" }
  if (days === -1) return { text: "Yesterday", tone: "late" }
  if (days === 0) return { text: "Today", tone: "today" }
  return {
    text: comingDayInWords(due, now, days),
    tone: days < 7 ? "soon" : "later",
  }
}

/** Whole calendar days from `now` to `day`, both local midnights. */
function daysFrom(now: Date, day: Date): number {
  return Math.round((day.getTime() - now.getTime()) / DAY_MS)
}

/**
 * A day still to come, `days` (at least 1) after `now`: "Tomorrow", a weekday
 * within the week, then the date in words. Both dates on a line say a coming
 * day this way.
 */
function comingDayInWords(day: Date, now: Date, days: number): string {
  if (days === 1) return "Tomorrow"
  if (days < 7) return day.toLocaleDateString(undefined, { weekday: "long" })
  return dateInWords(day, now)
}

/**
 * How a scheduled day reads against today: today's plan in ink, a plan that
 * slipped, or one still to come. There is no alert tone here by design: a
 * passed scheduled date is a plan that slipped, not a missed deadline, and
 * red stays the due date's (ADR-0017).
 */
export type ScheduledTone = "past" | "today" | "later"

/**
 * A scheduled day in words, measured from `today` (both `YYYY-MM-DD`):
 * "Today", "Tomorrow", a weekday within the week, then the date, as a coming
 * due day reads. A day that has passed says how long ago the plan was,
 * "scheduled yesterday", "scheduled 3 days ago", and past the same fortnight
 * the late wording counts to, the date in words ("scheduled 3 Feb 2026").
 * A done task's scheduled day reads plainly, as its due day does.
 */
export function describeScheduled(
  scheduledDate: string,
  today: string,
  { done = false }: { done?: boolean } = {},
): { text: string; tone: ScheduledTone } {
  const scheduled = localDay(scheduledDate)
  const now = localDay(today)

  if (done) return { text: dateInWords(scheduled, now), tone: "later" }

  const days = daysFrom(now, scheduled)

  if (days < -MAX_DAYS_LATE) {
    return {
      text: `scheduled ${dateInWords(scheduled, now)}`,
      tone: "past",
    }
  }
  if (days < -1) return { text: `scheduled ${-days} days ago`, tone: "past" }
  if (days === -1) return { text: "scheduled yesterday", tone: "past" }
  if (days === 0) return { text: "Today", tone: "today" }
  return { text: comingDayInWords(scheduled, now, days), tone: "later" }
}

/**
 * The warning's words: on a line, where the fact stands on its own, and
 * beside a task's Scheduled field, where the row's label already says what
 * is after the due date.
 */
export const SCHEDULED_AFTER_DUE = {
  line: "Scheduled after due",
  field: "After the due date",
} as const

/**
 * Whether an open task is planned for a day after its deadline: allowed, and
 * worth a warning on its line and in its own view. A finished task's plan no
 * longer matters, so it is never warned about. Both are `YYYY-MM-DD`, which
 * compare as strings in day order.
 */
export function scheduledAfterDue(
  task: Partial<Pick<TaskPublic, "scheduled_date" | "due_date" | "status">>,
): boolean {
  if (task.status === "done") return false
  if (!task.scheduled_date || !task.due_date) return false
  return task.scheduled_date > task.due_date
}

/**
 * Whether a task's line offers "Schedule for today" (FR-06.16): its plan has
 * slipped, or its deadline has passed and it is not already planned for
 * today. An overdue task planned for a later day still offers it; one
 * planned for today does not. A done task is past planning. `today` and both
 * dates are `YYYY-MM-DD`, which compare as strings in day order.
 */
export function canScheduleForToday(
  task: Partial<Pick<TaskPublic, "scheduled_date" | "due_date" | "status">>,
  today: string,
): boolean {
  if (task.status === "done") return false
  const scheduled = task.scheduled_date ?? null
  const due = task.due_date ?? null
  if (scheduled !== null && scheduled < today) return true
  return due !== null && due < today && scheduled !== today
}

/** "1/3" for a task with subtasks; nothing for one without. */
export function subtaskProgress(
  task: Pick<TaskPublic, "subtask_count" | "subtasks_done">,
): string | null {
  const total = task.subtask_count ?? 0
  if (total === 0) return null
  return `${task.subtasks_done ?? 0}/${total}`
}

/**
 * Whose a task is: "you" for the owner, the bot user's name, or, for a task
 * the owner holds in Review because a bot user handed it over, that bot
 * user's name, an arrow and "you". A deleted bot user is named all the same
 * (FR-08.19).
 *
 * A bot user's id is also in `assignee_id`, so the owner is the task with an
 * assignee id and no bot user. Every task has an assignee (ADR-0015); nothing
 * is said only when the caller did not pass the assignee at all, as a line
 * built from part of a task may not.
 */
function describeAssignee(
  task: Pick<
    Partial<TaskPublic>,
    "status" | "assignee_id" | "assignee_bot_user" | "handover"
  >,
): { text: string; handover: boolean; name?: string } | null {
  if (task.assignee_bot_user) {
    return { text: task.assignee_bot_user.name, handover: false }
  }
  if (task.assignee_id === undefined) return null
  if (task.status === "review" && task.handover) {
    return {
      text: `${task.handover.bot_user.name} → you`,
      handover: true,
      // The name alone, so a long one can give way before the arrow does.
      name: task.handover.bot_user.name,
    }
  }
  return { text: "you", handover: false }
}

/**
 * One fact the meta line states about a task, drawn with its own glyph; the
 * scheduled and due days also carry their tones.
 */
export type MetaFact =
  | { kind: "subtasks"; text: string }
  /** The day the work is planned for (ADR-0017). */
  | { kind: "scheduled"; text: string; tone: ScheduledTone }
  /** The deadline, flagged apart from the plan. */
  | { kind: "due"; text: string; tone: DueTone }
  /** The task is scheduled after its due date: allowed, but said. */
  | { kind: "afterDue"; text: string }
  | { kind: "recurrence"; text: string }
  | { kind: "tag"; text: string }
  /**
   * Whose task it is (FR-06.13). `handover` is the "bot → you" form, which
   * the line sets in a heavier grey than the other two.
   */
  | { kind: "assignee"; text: string; handover: boolean; name?: string }

/**
 * The line beneath a task's title: its facts, then the project it sits in,
 * which the row sets apart at the far right.
 */
export interface MetaLine {
  facts: MetaFact[]
  project: string | null
}

/**
 * What the line beneath a task's title says, in the order it says it: how far
 * through its subtasks it is, when it is scheduled, when it is due (and a
 * warning when the first is after the second), how it repeats and its tags,
 * and whose it is; then its project. Whatever the task does not have is left out, so a task
 * with nothing to say has an empty meta line and its row stays one line tall.
 */
export function metaLine(
  task: Partial<
    Pick<
      TaskPublic,
      | "subtask_count"
      | "subtasks_done"
      | "due_date"
      | "scheduled_date"
      | "recurrence"
      | "tags"
      | "status"
      | "assignee_id"
      | "assignee_bot_user"
      | "handover"
    >
  >,
  { today, projectName }: { today: string; projectName?: string },
): MetaLine {
  const facts: MetaFact[] = []
  const progress = subtaskProgress(task)
  if (progress) facts.push({ kind: "subtasks", text: progress })
  const done = task.status === "done"
  if (task.scheduled_date) {
    const scheduled = describeScheduled(task.scheduled_date, today, { done })
    facts.push({ kind: "scheduled", ...scheduled })
  }
  if (task.due_date) {
    facts.push({ kind: "due", ...describeDue(task.due_date, today, { done }) })
  }
  if (scheduledAfterDue(task)) {
    facts.push({ kind: "afterDue", text: SCHEDULED_AFTER_DUE.line })
  }
  if (task.recurrence) {
    facts.push({
      kind: "recurrence",
      text: describeRecurrence(task.recurrence),
    })
  }
  for (const tag of task.tags ?? []) facts.push({ kind: "tag", text: tag })
  const assignee = describeAssignee(task)
  if (assignee) facts.push({ kind: "assignee", ...assignee })
  return { facts, project: projectName || null }
}
