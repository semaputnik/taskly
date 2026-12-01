import { describe, expect, test } from "bun:test"

import { taskSearchSchema } from "./search"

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
