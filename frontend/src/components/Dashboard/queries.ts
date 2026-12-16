import { type QueryClient, useQueries } from "@tanstack/react-query"

import {
  activityQuery,
  currentUserQuery,
  projectsQuery,
  tasksQuery,
  warmQuery,
} from "@/lib/serverState"
import { BAND_STATUSES } from "./bands"
import { LOG_LINES } from "./shared"
import { lastNextDay } from "./when"

/**
 * Every request the day page makes, and nothing that draws it. Kept apart
 * from the sections so the route can start them as soon as it is matched,
 * while the sections' own code is still on its way: the route's loader
 * stays in the first bundle, and it only reaches for this module.
 */

type TasksQuery = Parameters<typeof tasksQuery>[0]

/** The Overdue band, as the task list is narrowed to show the whole of it. */
export const overdueSearch = () =>
  ({ overdue: true, status: BAND_STATUSES }) satisfies TasksQuery

/**
 * How many tasks each part asks for. The bands are sorted out of the parts'
 * answers (`dayBands`), so the parts are asked for whole rather than cut to
 * a preview: a part cut short would lose tasks from the band counts.
 */
const PART_LIMIT = 1000

/**
 * The bands' requests, in two overlapping parts no band reaches past: every
 * band is due by the last of the next three days, or scheduled by it. No one
 * filter says "this date or that one", so the two are asked for apart and
 * merged, and `dayBands` decides what lands where.
 */
export const dayQueries = () =>
  [
    tasksQuery({
      due_to: lastNextDay(),
      status: BAND_STATUSES,
      limit: PART_LIMIT,
    }),
    tasksQuery({
      scheduled_to: lastNextDay(),
      status: BAND_STATUSES,
      limit: PART_LIMIT,
    }),
    projectsQuery(),
  ] as const

/**
 * The Changes log: the bot users' changes in the window the page counts
 * from, newest first. Its count is also what the sentence under the date
 * says, so one request serves both through the cache.
 */
export const botChangesQuery = (since: string | null) =>
  activityQuery({
    by_bots: true,
    since: since ?? undefined,
    limit: LOG_LINES,
  })

/**
 * The reader's own changes in the same window, as a count alone: the log
 * folds them into one line at its end rather than list them.
 */
export const ownChangesQuery = (since: string | null) =>
  activityQuery({ by_user: true, since: since ?? undefined, limit: 1 })

/**
 * Start every request the day page will make, without waiting on any of
 * them: what is already cached is left alone, so a later navigation that
 * lands here again asks for nothing. A request that fails is the page's to
 * report, as it would be had the page asked first.
 */
export function prefetchDay(queryClient: QueryClient, since: string | null) {
  const [byDue, byPlan, projects] = dayQueries()
  void warmQuery(queryClient, byDue)
  void warmQuery(queryClient, byPlan)
  void warmQuery(queryClient, projects)
  void warmQuery(queryClient, botChangesQuery(since))
  void warmQuery(queryClient, ownChangesQuery(since))
  // Changes names the reader in its lines.
  void warmQuery(queryClient, currentUserQuery())
}

/**
 * Watch the day page's requests from the page, outside the sections'
 * boundary: each answer re-renders the page, and the sections come in with
 * that render. Left to resume on their own, React holds a boundary's content
 * back until 300ms after its skeleton was drawn.
 */
export function useWatchDay(since: string | null) {
  useQueries({
    queries: [
      ...dayQueries(),
      botChangesQuery(since),
      ownChangesQuery(since),
      currentUserQuery(),
    ],
  })
}
