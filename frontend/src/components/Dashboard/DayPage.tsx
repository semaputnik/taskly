import { useSuspenseQueries, useSuspenseQuery } from "@tanstack/react-query"
import { Link as RouterLink } from "@tanstack/react-router"
import { ErrorBoundary } from "react-error-boundary"

import type { TaskPublic } from "@/client"
import { useRecordList } from "@/components/Records/walk"
import {
  CompactTaskRow,
  CompactTaskRowPending,
} from "@/components/Tasks/CompactTaskRow"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { dayBands, isClearDay, needYou } from "./bands"
import { dayHeading, lede } from "./day"
import { botChangesQuery, dayQueries, overdueSearch } from "./queries"
import { PREVIEW_ROWS, textLink } from "./shared"
import { today } from "./when"

/**
 * The top of the day page: the date, the sentence of what needs the reader,
 * and the date bands — Overdue, Today and Next 3 days. Everything here is read straight off the page, with hairlines and
 * whitespace for structure rather than frames.
 */

function useDay() {
  // One hook, so the requests run side by side and the page is drawn once
  // they have all answered: a band arriving on its own would push the rest
  // of the page down after first paint.
  const [byDue, byPlan, projects] = useSuspenseQueries({
    queries: dayQueries(),
  })
  return {
    // The two parts overlap; `dayBands` shows each task once.
    bands: dayBands([...byDue.data.data, ...byPlan.data.data], today()),
    projectNames: Object.fromEntries(
      projects.data.data.map((project) => [project.id, project.name]),
    ) as Record<string, string>,
  }
}

/** How many changes the bot users made, as the second half of the sentence. */
function BotChanges({ since }: { since: string | null }) {
  const { data } = useSuspenseQuery(botChangesQuery(since))
  return lede({
    needYou: 0,
    changes: data.count,
    window: since ? "visit" : "ever",
  }).changes
}

/** The date: the day of the month large, the weekday, month and year beside. */
export function DayHeading() {
  const now = new Date()
  const { day, rest } = dayHeading(now)
  return (
    <h1 className="mb-1.5 leading-none">
      <time
        dateTime={today()}
        className="flex flex-wrap items-baseline gap-x-3.5 gap-y-1"
      >
        <span className="text-[56px] font-bold tracking-[-0.035em] tabular-nums">
          {day}
        </span>
        <span className="text-ink-2 text-[17px] font-medium">{rest}</span>
      </time>
    </h1>
  )
}

/** The sentence and the bands while they are on their way: the same shape. */
export function DayPending() {
  return (
    <>
      <div className="mb-8 flex h-[1.45em] items-center">
        <Skeleton className="h-4 w-80 max-w-full" />
      </div>
      {["Overdue", "Today"].map((label) => (
        <Band key={label} label={label} count={null}>
          {Array.from({ length: 2 }).map((_, index) => (
            <CompactTaskRowPending key={index} flush />
          ))}
        </Band>
      ))}
    </>
  )
}

/**
 * One muted sentence of real counts — what needs the reader, and how many
 * changes their bot users made since the last visit — then the date bands.
 * When nothing is overdue or in Today, the page says so in a sentence rather
 * than drawing empty boxes, and still shows what is coming up.
 */
export function Day({ since }: { since: string | null }) {
  const { bands, projectNames } = useDay()
  const { needs } = lede({
    needYou: needYou(bands),
    changes: 0,
    window: "visit",
  })
  const clear = isClearDay(bands)
  // Overdue alone is cut to a preview: the task list can be narrowed to the
  // whole of it. No one filter there holds Today or Next 3 days, so those
  // are drawn whole rather than handing off to a list that is not them.
  const overdue = bands.overdue.slice(0, PREVIEW_ROWS)
  // The column walks the bands in the order they are read: first.
  useRecordList(
    0,
    [...overdue, ...bands.today, ...bands.next].map((task) => task.id),
  )

  return (
    <>
      <p className="text-ink-3 mb-8">
        <span className="text-ink font-medium">{needs}</span>{" "}
        {/* An activity log that cannot be read costs this half of the
            sentence and the Changes log, which says so; the bands stand. */}
        <ErrorBoundary fallback={null}>
          <BotChanges since={since} />
        </ErrorBoundary>
      </p>

      {clear ? (
        <p className="text-ink-2 mb-9">
          Nothing is overdue or planned for today.
          {bands.next.length === 0 &&
            " Nothing is coming up in the next three days either."}
        </p>
      ) : (
        <>
          {bands.overdue.length > 0 && (
            <Band label="Overdue" count={bands.overdue.length} tone="late">
              <Lines tasks={overdue} projectNames={projectNames} />
              {bands.overdue.length > PREVIEW_ROWS && (
                <BandMoreLink
                  count={bands.overdue.length - PREVIEW_ROWS}
                  search={overdueSearch()}
                />
              )}
            </Band>
          )}
          {bands.today.length > 0 && (
            <Band label="Today" count={bands.today.length}>
              <Lines tasks={bands.today} projectNames={projectNames} />
            </Band>
          )}
        </>
      )}
      {bands.next.length > 0 && (
        <Band label="Next 3 days" count={bands.next.length}>
          <Lines tasks={bands.next} projectNames={projectNames} />
        </Band>
      )}
    </>
  )
}

/** A date band: a plain group under a hairline heading. */
function Band({
  label,
  count,
  tone = "default",
  children,
}: {
  label: string
  /** Null while the band is on its way. */
  count: number | null
  tone?: "default" | "late"
  children: React.ReactNode
}) {
  return (
    <section className="mb-9">
      <h2
        className={cn(
          "border-rule-strong flex items-baseline gap-2 border-b pb-2 text-[13px] font-semibold",
          tone === "late" && "text-late",
        )}
      >
        {label}
        {count !== null && (
          <span className="text-ink-3 font-mono text-xs font-normal">
            {count}
          </span>
        )}
      </h2>
      {children}
    </section>
  )
}

function Lines({
  tasks,
  projectNames,
}: {
  tasks: TaskPublic[]
  projectNames: Record<string, string>
}) {
  return tasks.map((task) => (
    <CompactTaskRow
      key={task.id}
      task={task}
      projectName={projectNames[task.project_id]}
      receipt
      flush
    />
  ))
}

/** The link that ends a band too long to show, into the task list. */
function BandMoreLink({
  count,
  search,
}: {
  count: number
  search: Record<string, unknown>
}) {
  return (
    <RouterLink
      to="/tasks"
      search={search}
      className={cn(textLink, "text-ink-3 inline-block pt-2 text-[13px]")}
    >
      {count} more <span aria-hidden>→</span>
    </RouterLink>
  )
}
