import { describe, expect, test } from "bun:test"

import type { TaskPublic } from "@/client"
import { dayBands, isClearDay, needYou } from "./bands"

const TODAY = "2026-12-16"

let filed = 0
/** A task as the API returns it, with only what a band reads set. */
function task(
  title: string,
  dates: Partial<
    Pick<TaskPublic, "due_date" | "scheduled_date" | "status" | "priority">
  > = {},
): TaskPublic {
  filed += 1
  return {
    id: title,
    title,
    status: "todo",
    project_id: "inbox",
    assignee_id: "me",
    created_at: `2026-12-01T08:00:${String(filed).padStart(2, "0")}Z`,
    ...dates,
  }
}

const titles = (tasks: TaskPublic[]) => tasks.map((each) => each.title)

/** Each band's titles, sorted, so a test reads membership alone. */
function bandsOf(tasks: TaskPublic[]) {
  const bands = dayBands(tasks, TODAY)
  return {
    overdue: titles(bands.overdue).sort(),
    today: titles(bands.today).sort(),
    next: titles(bands.next).sort(),
  }
}

describe("the day page's bands", () => {
  test("Overdue holds the tasks whose due date has passed", () => {
    expect(
      bandsOf([
        task("Pay the rent", { due_date: "2026-12-14" }),
        task("Due today", { due_date: TODAY }),
      ]).overdue,
    ).toEqual(["Pay the rent"])
  })

  test("Today holds today's plan, a plan that rolled forward, and what is due today", () => {
    expect(
      bandsOf([
        task("Planned for today", { scheduled_date: TODAY }),
        task("Rolled forward", { scheduled_date: "2026-12-10" }),
        task("Due today, unplanned", { due_date: TODAY }),
        task("Due today, planned later", {
          due_date: TODAY,
          scheduled_date: "2026-12-18",
        }),
        task("Planned tomorrow", { scheduled_date: "2026-12-17" }),
        task("Undated"),
      ]).today,
    ).toEqual([
      "Due today, planned later",
      "Due today, unplanned",
      "Planned for today",
      "Rolled forward",
    ])
  })

  test("Next 3 days holds what is planned for, or due on, one of the next three days", () => {
    expect(
      bandsOf([
        task("Planned tomorrow", { scheduled_date: "2026-12-17" }),
        task("Due in three days", { due_date: "2026-12-19" }),
        task("Planned in three days, due later", {
          scheduled_date: "2026-12-19",
          due_date: "2027-01-10",
        }),
        task("Due in four days", { due_date: "2026-12-20" }),
        task("Planned in four days", { scheduled_date: "2026-12-20" }),
      ]).next,
    ).toEqual([
      "Due in three days",
      "Planned in three days, due later",
      "Planned tomorrow",
    ])
  })

  test("a task in several bands shows once, in the highest", () => {
    const lateAndPlanned = task("Late, planned for today", {
      due_date: "2026-12-15",
      scheduled_date: TODAY,
    })
    const plannedAndDueSoon = task("Rolled forward, due tomorrow", {
      scheduled_date: "2026-12-12",
      due_date: "2026-12-17",
    })
    const lateAndPlannedSoon = task("Late, planned tomorrow", {
      due_date: "2026-12-01",
      scheduled_date: "2026-12-17",
    })
    // The day page asks for the bands in overlapping parts, so one task can
    // arrive more than once.
    expect(
      bandsOf([
        lateAndPlanned,
        plannedAndDueSoon,
        lateAndPlannedSoon,
        lateAndPlanned,
        plannedAndDueSoon,
      ]),
    ).toEqual({
      overdue: ["Late, planned for today", "Late, planned tomorrow"],
      today: ["Rolled forward, due tomorrow"],
      next: [],
    })
  })

  test("Waiting and done tasks have no band; Backlog does", () => {
    expect(
      bandsOf([
        task("Chase the plumber", {
          due_date: "2026-12-01",
          status: "waiting",
        }),
        task("Hear back today", { scheduled_date: TODAY, status: "waiting" }),
        task("Already paid", { due_date: "2026-12-01", status: "done" }),
        task("File the taxes", { due_date: "2026-12-01", status: "backlog" }),
        task("Someday soon", { due_date: "2026-12-18", status: "backlog" }),
        task("In review", { scheduled_date: TODAY, status: "review" }),
        task("Under way", { due_date: TODAY, status: "in_progress" }),
      ]),
    ).toEqual({
      overdue: ["File the taxes"],
      today: ["In review", "Under way"],
      next: ["Someday soon"],
    })
  })

  test("each band reads the most pressing first, then in the order filed", () => {
    const bands = dayBands(
      [
        task("No priority", { due_date: TODAY }),
        task("P4", { due_date: TODAY, priority: "P4" }),
        task("P3", { scheduled_date: TODAY, priority: "P3" }),
        task("P1", { due_date: TODAY, priority: "P1" }),
        task("P2", { scheduled_date: "2026-12-01", priority: "P2" }),
      ].reverse(),
      TODAY,
    )
    expect(titles(bands.today)).toEqual(["P1", "P2", "P3", "No priority", "P4"])
  })

  test("the turn of a month and a year is a day like any other", () => {
    const bands = dayBands(
      [
        task("New Year's Eve", { due_date: "2026-12-31" }),
        task("Second of January", { scheduled_date: "2027-01-02" }),
        task("Third of January", { scheduled_date: "2027-01-03" }),
      ],
      "2026-12-30",
    )
    expect(titles(bands.next)).toEqual(["New Year's Eve", "Second of January"])
  })
})

describe("what needs the reader today", () => {
  test("is Overdue and Today together, not what is coming up", () => {
    const bands = dayBands(
      [
        task("Late", { due_date: "2026-12-01" }),
        task("Planned", { scheduled_date: TODAY }),
        task("Due", { due_date: TODAY }),
        task("Tomorrow", { due_date: "2026-12-17" }),
      ],
      TODAY,
    )
    expect(needYou(bands)).toBe(3)
    expect(isClearDay(bands)).toBe(false)
  })

  test("a day with only what is coming up is clear", () => {
    const bands = dayBands(
      [task("Tomorrow", { scheduled_date: "2026-12-17" })],
      TODAY,
    )
    expect(needYou(bands)).toBe(0)
    expect(isClearDay(bands)).toBe(true)
  })
})
