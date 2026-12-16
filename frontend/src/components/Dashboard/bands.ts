import type { TaskPublic, TaskStatus } from "@/client"
import { OPEN_STATUSES } from "@/components/Tasks/statuses"
import { addDays, NEXT_DAYS } from "./when"

/**
 * Which of the day page's bands a task belongs in (FR-06.11): the one place
 * the rules live. The page asks the API for the bands in overlapping parts,
 * and hands every answer here to be sorted into the bands.
 *
 * - Overdue: the due date has passed.
 * - Today: scheduled for today or an earlier day (a plan that slipped rolls
 *   forward), or due today.
 * - Next 3 days: scheduled for, or due on, one of the next three days.
 *
 * A task shows once, in the highest band it qualifies for.
 */

export interface DayBands {
  overdue: TaskPublic[]
  today: TaskPublic[]
  next: TaskPublic[]
}

type Band = keyof DayBands

/**
 * The bands take every open status but Waiting, Backlog included: a date
 * counts whatever the task's status, and a waiting task's next move is
 * someone else's. Nor are they narrowed to the reader as assignee: a late
 * task on a bot user is late all the same.
 */
export const BAND_STATUSES: TaskStatus[] = OPEN_STATUSES.filter(
  (status) => status !== "waiting",
)

function bandOf(task: TaskPublic, today: string): Band | null {
  if (!BAND_STATUSES.includes(task.status)) return null
  // Plain `YYYY-MM-DD` days, so the strings compare as the days do.
  const due = task.due_date ?? null
  const scheduled = task.scheduled_date ?? null
  if (due !== null && due < today) return "overdue"
  if ((scheduled !== null && scheduled <= today) || due === today) {
    return "today"
  }
  const last = addDays(today, NEXT_DAYS)
  const soon = (day: string | null) =>
    day !== null && day > today && day <= last
  if (soon(scheduled) || soon(due)) return "next"
  return null
}

// No priority reads as P4, as the API's priority sort has it.
const PRIORITY_RANK: Record<string, number> = { P1: 1, P2: 2, P3: 3 }
const rank = (task: TaskPublic) => PRIORITY_RANK[task.priority ?? ""] ?? 4

/** The API's priority order: most pressing first, then the order filed. */
function byPriority(a: TaskPublic, b: TaskPublic): number {
  return (
    rank(a) - rank(b) ||
    (a.created_at ?? "").localeCompare(b.created_at ?? "") ||
    a.id.localeCompare(b.id)
  )
}

/** Every task given, each in its band once, each band in priority order. */
export function dayBands(tasks: TaskPublic[], today: string): DayBands {
  const bands: DayBands = { overdue: [], today: [], next: [] }
  const seen = new Set<string>()
  for (const task of tasks) {
    if (seen.has(task.id)) continue
    seen.add(task.id)
    const band = bandOf(task, today)
    if (band) bands[band].push(task)
  }
  for (const band of Object.values(bands)) band.sort(byPriority)
  return bands
}

/** What the sentence under the date counts: Overdue and Today (FR-06.12). */
export const needYou = (bands: DayBands) =>
  bands.overdue.length + bands.today.length

/**
 * A day with nothing in Overdue or Today, which the page says in a sentence
 * rather than drawing the two bands empty.
 */
export const isClearDay = (bands: DayBands) => needYou(bands) === 0
