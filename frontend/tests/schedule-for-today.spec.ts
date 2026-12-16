import { expect, type Page, test } from "@playwright/test"
import { isoDay } from "../src/lib/dates"
import { newUser, userApi } from "./utils/account"
import { taskLine } from "./utils/tasks"

test.use({ storageState: { cookies: [], origins: [] } })

/** A local calendar day this many days from today, as the API takes it. */
function day(offset: number): string {
  const date = new Date()
  date.setDate(date.getDate() + offset)
  return isoDay(date)
}

const band = (page: Page, name: RegExp) =>
  page.locator("section").filter({ has: page.getByRole("heading", { name }) })

/** A band's line, found by its task's title. */
const bandLine = (page: Page, name: RegExp, title: string) =>
  band(page, name)
    .locator(":scope > div")
    .filter({ has: page.getByRole("link", { name: title, exact: true }) })

const scheduleButton = (page: Page, title: string) =>
  page.getByRole("button", { name: `Schedule for today: ${title}` })

async function seed(page: Page) {
  await newUser(page)
  const api = await userApi(page)
  // A plan that slipped two days ago: in Today, "scheduled 2 days ago".
  await api.create("/tasks/", {
    title: "Check the summary",
    scheduled_date: day(-2),
  })
  // A missed deadline with no plan: in Overdue.
  await api.create("/tasks/", { title: "Pay the rent", due_date: day(-1) })
  // A missed deadline already planned for today: nothing to offer.
  await api.create("/tasks/", {
    title: "Renew the passport",
    due_date: day(-1),
    scheduled_date: day(0),
  })
  // A plan still to come: nothing to offer either.
  await api.create("/tasks/", {
    title: "Book the dentist",
    scheduled_date: day(1),
  })
}

test("Schedule for today on the day page rolls a slipped plan and commits an overdue task to today", async ({
  page,
}) => {
  await seed(page)
  await page.goto("/")

  // Read once the lines are drawn, so an absent button is really absent.
  await expect(scheduleButton(page, "Check the summary")).toBeVisible()
  await expect(scheduleButton(page, "Pay the rent")).toBeVisible()
  await expect(scheduleButton(page, "Renew the passport")).toHaveCount(0)
  await expect(scheduleButton(page, "Book the dentist")).toHaveCount(0)

  // The slipped plan stays in Today and loses its "N days ago".
  const slipped = bandLine(page, /^Today/, "Check the summary")
  await expect(slipped).toContainText("scheduled 2 days ago")
  await scheduleButton(page, "Check the summary").click()
  await expect(scheduleButton(page, "Check the summary")).toHaveCount(0)
  await expect(slipped).not.toContainText("days ago")
  await expect(slipped).toContainText("Today")

  // The overdue task stays in Overdue, now reading scheduled today. Reached
  // from the keyboard: the button is a stop of its own.
  const late = bandLine(page, /^Overdue/, "Pay the rent")
  await expect(late).toContainText("Yesterday")
  await scheduleButton(page, "Pay the rent").focus()
  await page.keyboard.press("Enter")
  await expect(scheduleButton(page, "Pay the rent")).toHaveCount(0)
  // The reader keeps their place on the line, and hears what happened.
  await expect(
    late.getByRole("link", { name: "Pay the rent", exact: true }),
  ).toBeFocused()
  // The line has the status mark's live region too: find this one by its words.
  await expect(
    late
      .getByRole("status")
      .filter({ hasText: "Scheduled Pay the rent for today" }),
  ).toHaveAttribute("aria-live", "polite")
  await expect(late).toContainText("Yesterday")
  await expect(
    late.getByText("Scheduled:", { exact: true }).locator(".."),
  ).toContainText("Today")

  // An ordinary change: no notice, and the activity log records it.
  await expect(page.locator("[data-sonner-toast]")).toHaveCount(0)
  await page.goto("/activity")
  for (const title of ["Check the summary", "Pay the rent"]) {
    await expect(
      page
        .getByRole("listitem")
        .filter({ hasText: title })
        .filter({ hasText: /Changed the scheduled date of/ }),
    ).toHaveCount(1)
  }
})

test("Schedule for today works from the task list", async ({ page }) => {
  await seed(page)
  await page.goto("/tasks")

  // Read once the lines are drawn, so an absent button is really absent.
  await expect(scheduleButton(page, "Check the summary")).toBeVisible()
  await expect(scheduleButton(page, "Pay the rent")).toBeVisible()
  await expect(scheduleButton(page, "Renew the passport")).toHaveCount(0)
  await expect(scheduleButton(page, "Book the dentist")).toHaveCount(0)

  const slipped = taskLine(page, "Check the summary")
  await scheduleButton(page, "Check the summary").click()
  await expect(scheduleButton(page, "Check the summary")).toHaveCount(0)
  await expect(slipped).not.toContainText("days ago")
  await expect(slipped).toContainText("Today")

  const late = taskLine(page, "Pay the rent")
  await scheduleButton(page, "Pay the rent").click()
  await expect(scheduleButton(page, "Pay the rent")).toHaveCount(0)
  await expect(late).toContainText("Yesterday")
  await expect(
    late.getByText("Scheduled:", { exact: true }).locator(".."),
  ).toContainText("Today")
})
