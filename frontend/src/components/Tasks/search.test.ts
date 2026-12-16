import { describe, expect, test } from "bun:test"

import { clearedFilters, hasActiveFilters, taskSearchSchema } from "./search"

const BOT = "6f1c2a52-1d2e-4c55-9a39-2d0f5b0c7e11"

describe("the task list's assignee filter", () => {
  test("takes the user or a bot user", () => {
    expect(taskSearchSchema.parse({ assignee: "me" }).assignee).toBe("me")
    expect(taskSearchSchema.parse({ assignee: BOT }).assignee).toBe(BOT)
  })

  test("drops an old link's Unassigned, since every task has an assignee", () => {
    const search = taskSearchSchema.parse({
      assignee: "unassigned",
      priority: "P1",
    })
    expect(search.assignee).toBeUndefined()
    expect(search.priority).toBe("P1")
  })
})

describe("the task list's scheduled filter and order", () => {
  test("reads a scheduled range, no plan, and the scheduled order from the URL", () => {
    const search = taskSearchSchema.parse({
      scheduled_from: "2026-10-01",
      scheduled_to: "2026-10-09",
      sort: "scheduled_date",
      order: "desc",
    })
    expect(search.scheduled_from).toBe("2026-10-01")
    expect(search.scheduled_to).toBe("2026-10-09")
    expect(search.sort).toBe("scheduled_date")
    expect(taskSearchSchema.parse({ unscheduled: true }).unscheduled).toBe(true)
  })

  test("counts as a filter that Clear drops", () => {
    expect(hasActiveFilters({ unscheduled: true })).toBe(true)
    expect(hasActiveFilters({ scheduled_to: "2026-10-09" })).toBe(true)
    expect(clearedFilters()).toMatchObject({
      scheduled_from: undefined,
      scheduled_to: undefined,
      unscheduled: undefined,
    })
    expect(Object.keys(clearedFilters())).toContain("unscheduled")
  })
})
