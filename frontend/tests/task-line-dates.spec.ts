import { expect, type Locator, test } from "@playwright/test"
import { isoDay } from "../src/lib/dates"
import { newUser, userApi } from "./utils/account"
import { taskLine } from "./utils/tasks"

test.use({ storageState: { cookies: [], origins: [] } })

/** The day `days` from today (negative for one gone by), as the API writes it. */
const fromToday = (days: number) => {
  const date = new Date()
  date.setDate(date.getDate() + days)
  return isoDay(date)
}

/** A line's scheduled day, due day and warning, as they read and are coloured. */
async function expectTwoDates(line: Locator) {
  // The plan, then the deadline: two facts, each named for a screen reader.
  await expect(line).toContainText(
    /Scheduled:\s*scheduled 3 days ago.*Due:\s*Today/,
  )
  // A slipped plan is never red.
  await expect(
    line.getByText("scheduled 3 days ago").locator("xpath=.."),
  ).not.toHaveClass(/text-late/)
}

test("A task line says the scheduled date and the due date apart, in the same words on every screen", async ({
  page,
}) => {
  await newUser(page)
  const api = await userApi(page)
  const parent = await api.create("/tasks/", { title: "Move house" })
  // Due today, so the day page's Due today band shows it as well.
  await api.create("/tasks/", {
    title: "Book the van",
    parent_id: parent.id,
    scheduled_date: fromToday(-3),
    due_date: fromToday(0),
  })
  await api.create("/tasks/", {
    title: "Pay the deposit",
    scheduled_date: fromToday(-2),
    due_date: fromToday(-2),
  })
  await api.create("/tasks/", {
    title: "Pack the books",
    scheduled_date: fromToday(5),
    due_date: fromToday(4),
  })

  // The day page.
  await page.goto("/")
  const dayLine = page
    .locator("section")
    .filter({ has: page.getByRole("heading", { name: /^Due today/ }) })
    .locator("div")
    .filter({ has: page.getByRole("link", { name: "Book the van" }) })
    // The outermost match is the row; the rest are its own lines.
    .first()
  await expectTwoDates(dayLine)

  // The task list.
  await page.goto("/tasks")
  await expectTwoDates(taskLine(page, "Book the van"))

  // Only the passed due date is red, never the passed plan beside it.
  const late = taskLine(page, "Pay the deposit")
  await expect(late.getByText("2 days late").locator("xpath=..")).toHaveClass(
    /text-late/,
  )
  await expect(
    late.getByText("scheduled 2 days ago").locator("xpath=.."),
  ).not.toHaveClass(/text-late/)

  // A plan after the deadline is allowed, and said.
  await expect(taskLine(page, "Pack the books")).toContainText(
    /Warning:\s*Scheduled after due/,
  )
  await expect(taskLine(page, "Book the van")).not.toContainText(
    "Scheduled after due",
  )

  // The subtask line in its parent's column.
  await page.goto(`/tasks?task=${parent.id}`)
  const subtask = page
    .getByRole("complementary", { name: "Move house" })
    .getByRole("region", { name: "Subtasks" })
    .getByRole("listitem")
    .filter({ hasText: "Book the van" })
  await expectTwoDates(subtask)
})

test("A task's own view warns when it is scheduled after its due date", async ({
  page,
}) => {
  await newUser(page)
  const api = await userApi(page)
  const task = await api.create("/tasks/", {
    title: "Renew the passport",
    scheduled_date: fromToday(10),
    due_date: fromToday(7),
  })

  await page.goto(`/tasks?task=${task.id}`)
  const panel = page.getByRole("complementary", { name: "Renew the passport" })
  await expect(panel.getByText("After the due date")).toBeVisible()

  // Moving the plan back before the deadline takes the warning away.
  await api.patch(`/tasks/${task.id}`, { scheduled_date: fromToday(6) })
  await page.reload()
  await expect(
    panel.getByRole("button", { name: /^Scheduled date/ }),
  ).toBeVisible()
  await expect(panel.getByText("After the due date")).toHaveCount(0)
})
