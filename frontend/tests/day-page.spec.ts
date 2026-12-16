import { expect, type Locator, type Page, test } from "@playwright/test"
import { isoDay } from "../src/lib/dates"
import { newUser, userApi } from "./utils/account"

test.use({ storageState: { cookies: [], origins: [] } })

/** A local calendar day this many days from today, as the API takes it. */
function day(offset: number): string {
  const date = new Date()
  date.setDate(date.getDate() + offset)
  return isoDay(date)
}

const band = (page: Page, name: RegExp) =>
  page.locator("section").filter({ has: page.getByRole("heading", { name }) })

async function seed(
  page: Page,
  tasks: {
    title: string
    status?: string
    due_date?: string
    scheduled_date?: string
  }[],
) {
  const api = await userApi(page)
  for (const task of tasks) await api.create("/tasks/", task)
}

/** The day page's three date bands, together. */
const dateBands = (page: Page) =>
  page.locator("section").filter({
    has: page.getByRole("heading", { name: /^(Overdue|Today|Next 3 days)/ }),
  })

test("The bands read both dates, take every open status but Waiting, and show each task once", async ({
  page,
}) => {
  await newUser(page)
  await seed(page, [
    { title: "Pay the rent", due_date: day(-2), status: "todo" },
    { title: "File the taxes", due_date: day(-1), status: "backlog" },
    { title: "Chase the plumber", due_date: day(-3), status: "waiting" },
    // Late and planned for today: the missed deadline wins.
    { title: "Renew the passport", due_date: day(-1), scheduled_date: day(0) },
    { title: "Order groceries", due_date: day(0), status: "in_progress" },
    // A plan that slipped rolls forward into Today.
    { title: "Check the summary", scheduled_date: day(-2), status: "review" },
    { title: "Hear back today", due_date: day(0), status: "waiting" },
    // Planned for today and due tomorrow: Today, not Next 3 days.
    { title: "Draft the brief", scheduled_date: day(0), due_date: day(1) },
    { title: "Rewrite the copy", due_date: day(3) },
    { title: "Book the dentist", scheduled_date: day(1), status: "backlog" },
    { title: "Too far to plan", scheduled_date: day(4) },
    { title: "Too far to be due", due_date: day(4) },
    { title: "Someday", due_date: day(20) },
  ])
  // A late task on a bot user, filed by the bot user itself: the bands are
  // not narrowed to the reader as assignee, and the filing is its change.
  const api = await userApi(page)
  const project = await api.create("/projects/", { name: "Support queue" })
  const bot = await api.create("/bot-users/", {
    name: "Triage agent",
    scope: { project_ids: [project.id], permissions: { create_tasks: true } },
  })
  const { token } = await api.create(`/bot-users/${bot.id}/token`)
  const filed = await page.request.post(`${api.url}/tasks/`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      title: "Answer the refund",
      project_id: project.id,
      due_date: day(-1),
      assignee_id: bot.id,
    },
  })
  expect(filed.ok()).toBe(true)
  await page.goto("/")

  const overdue = band(page, /^Overdue/)
  await expect(overdue.getByRole("heading")).toHaveText(/^Overdue\s*4$/)
  await expect(overdue).toContainText("Answer the refund")
  await expect(overdue).toContainText("Pay the rent")
  // Backlog is open like any other status: its due date counts.
  await expect(overdue).toContainText("File the taxes")
  await expect(overdue).toContainText("Renew the passport")
  await expect(overdue).not.toContainText("Chase the plumber")

  const today = band(page, /^Today/)
  await expect(today.getByRole("heading")).toHaveText(/^Today\s*3$/)
  await expect(today).toContainText("Order groceries")
  await expect(today).toContainText("Check the summary")
  await expect(today).toContainText("Draft the brief")
  await expect(today).not.toContainText("Hear back today")
  // The slipped plan says how long ago it was planned, from its own line.
  await expect(
    today
      .locator("div")
      .filter({ has: page.getByRole("link", { name: "Check the summary" }) })
      .first(),
  ).toContainText("scheduled 2 days ago")

  const next = band(page, /^Next 3 days/)
  await expect(next.getByRole("heading")).toHaveText(/^Next 3 days\s*2$/)
  await expect(next).toContainText("Rewrite the copy")
  await expect(next).toContainText("Book the dentist")

  // Nothing past the third day, and no task in two bands.
  const bands = dateBands(page)
  await expect(bands).toHaveCount(3)
  for (const title of [
    "Too far to plan",
    "Too far to be due",
    "Someday",
    "Chase the plumber",
    "Hear back today",
  ]) {
    await expect(bands.getByRole("link", { name: title })).toHaveCount(0)
  }
  for (const title of [
    "Answer the refund",
    "Pay the rent",
    "File the taxes",
    "Renew the passport",
    "Order groceries",
    "Check the summary",
    "Draft the brief",
    "Rewrite the copy",
    "Book the dentist",
  ]) {
    await expect(
      bands.getByRole("link", { name: title, exact: true }),
    ).toHaveCount(1)
  }

  // Waiting has no band of its own, and the week's band is gone.
  await expect(page.getByRole("heading", { name: /Waiting/ })).toHaveCount(0)
  await expect(page.getByText(/This week|later this week/)).toHaveCount(0)

  await expect(page.getByText("7 need you.")).toBeVisible()
  // A first visit counts every change the bot users have made, and only
  // those: the reader's own seeding is not part of the count.
  await expect(
    page.getByText("Your bot users have made 1 change so far."),
  ).toBeVisible()
})

test("A band too long to show hands off to the list narrowed the same way", async ({
  page,
}) => {
  await newUser(page)
  await seed(
    page,
    Array.from({ length: 7 }, (_, index) => ({
      title: `Late ${index + 1}`,
      due_date: day(-1),
    })),
  )
  await page.goto("/")

  const overdue = band(page, /^Overdue/)
  await expect(overdue.getByRole("heading")).toHaveText(/^Overdue\s*7$/)
  await overdue.getByRole("link", { name: "2 more" }).click()
  await expect(page).toHaveURL(/\/tasks\?.*overdue=true/)
  await expect(
    page.getByRole("button", {
      name: "Status: Backlog, To do, In progress, Review",
    }),
  ).toBeVisible()
  await expect(page.getByText("Late 7")).toBeVisible()
})

test("A clear day says so in a sentence, and still shows what is coming up", async ({
  page,
}) => {
  await newUser(page)
  await seed(page, [
    { title: "Rewrite the copy", due_date: day(2) },
    { title: "Book the dentist", scheduled_date: day(3) },
  ])
  await page.goto("/")

  await expect(page.getByText("Nothing needs you today.")).toBeVisible()
  await expect(
    page.getByText("Nothing is overdue or planned for today.", {
      exact: true,
    }),
  ).toBeVisible()
  await expect(page.getByRole("heading", { name: /^Overdue/ })).toHaveCount(0)
  await expect(page.getByRole("heading", { name: /^Today/ })).toHaveCount(0)
  const next = band(page, /^Next 3 days/)
  await expect(next.getByRole("heading")).toHaveText(/^Next 3 days\s*2$/)
  await expect(next).toContainText("Rewrite the copy")
  await expect(next).toContainText("Book the dentist")
})

test("Nothing in the next three days is said too", async ({ page }) => {
  await newUser(page)
  await seed(page, [{ title: "Someday", due_date: day(4) }])
  await page.goto("/")

  await expect(
    page.getByText(
      "Nothing is overdue or planned for today. Nothing is coming up in the next three days either.",
    ),
  ).toBeVisible()
  await expect(dateBands(page)).toHaveCount(0)
})

test("The next visit counts the bot users' changes since the last one", async ({
  page,
  context,
}) => {
  await newUser(page)
  await page.goto("/")
  await expect(
    page.getByText("No bot user has changed anything yet."),
  ).toBeVisible()
  // A reload is the same visit.
  await page.reload()
  await expect(
    page.getByText("No bot user has changed anything yet."),
  ).toBeVisible()

  // A new tab is a new visit, counted from the last look.
  const later = await context.newPage()
  await later.goto("/")
  await expect(
    later.getByText("No bot user has changed anything yet."),
  ).toBeVisible()
})

const notice = (page: Page) =>
  page.locator("[data-sonner-toast]").filter({ hasText: "created" })

test("The capture line makes the task at once, and the key still opens the draft", async ({
  page,
}) => {
  await newUser(page)
  await page.goto("/")

  const line = page.getByRole("combobox", { name: "Add a task" })
  const sent = page.waitForRequest(
    (request) =>
      request.method() === "POST" && /\/tasks\/$/.test(request.url()),
  )
  await line.fill("Call the bank")
  await line.press("Enter")

  // One request carrying the title and nothing the reader did not choose.
  const body = (await sent).postDataJSON()
  expect(body.title).toBe("Call the bank")
  expect(body).not.toHaveProperty("project_id")
  expect(body).not.toHaveProperty("status")
  await expect(notice(page)).toContainText("“Call the bank” created in Inbox")
  // No panel opened, and the line is ready for the next thought.
  await expect(page.locator("[data-record-column]")).toHaveCount(0)
  await expect(line).toHaveValue("")
  await expect(line).toBeFocused()

  const api = await userApi(page)
  const tasks = (await (await api.get("/tasks/")).json()).data
  expect(tasks).toHaveLength(1)
  expect(tasks[0]).toMatchObject({ title: "Call the bank", status: "todo" })
  const projects = (await (await api.get("/projects/")).json()).data
  expect(tasks[0].project_id).toBe(
    projects.find((project: { is_inbox: boolean }) => project.is_inbox).id,
  )

  // The key still opens the full draft, empty.
  await page.getByRole("heading", { level: 1 }).click()
  await page.keyboard.press("c")
  await expect(
    page
      .locator("[data-record-column]")
      .getByRole("textbox", { name: "Task title" }),
  ).toHaveValue("")
})

test("An empty line makes nothing", async ({ page }) => {
  await newUser(page)
  await page.goto("/")

  const requests: string[] = []
  page.on("request", (request) => {
    if (request.method() === "POST") requests.push(request.url())
  })
  const line = page.getByRole("combobox", { name: "Add a task" })
  await line.press("Enter")
  await line.fill("   ")
  await line.press("Enter")
  await expect(line).toBeFocused()
  await expect(page.locator("[data-sonner-toast]")).toHaveCount(0)
  expect(requests).toEqual([])
})

test("The notice's Open lands on the task's panel", async ({ page }) => {
  await newUser(page)
  await page.goto("/")

  const line = page.getByRole("combobox", { name: "Add a task" })
  await line.fill("Order milk")
  await line.press("Enter")
  await notice(page).getByRole("button", { name: "Open" }).click()

  await expect(page).toHaveURL(/task=[0-9a-f-]{36}/)
  await expect(
    page.getByRole("complementary", { name: "Order milk" }),
  ).toBeVisible()
})

test("Undo deletes the task, and the activity log keeps both acts", async ({
  page,
}) => {
  await newUser(page)
  await page.goto("/")

  const line = page.getByRole("combobox", { name: "Add a task" })
  await line.fill("Order milk")
  await line.press("Enter")
  await notice(page).getByRole("button", { name: "Undo" }).click()
  await expect(notice(page)).toHaveCount(0)

  const api = await userApi(page)
  await expect
    .poll(async () => (await (await api.get("/tasks/")).json()).count)
    .toBe(0)

  await page.goto("/activity")
  const rows = page.getByRole("listitem").filter({ hasText: "Order milk" })
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(0)).toContainText("Deleted Order milk")
  await expect(rows.nth(1)).toContainText("Created Order milk in Inbox")
})

const changesLog = (page: Page) => band(page, /^Changes/)

/** A bot user of the reader's with every task permission in one project. */
async function botWithProject(page: Page, name: string) {
  const api = await userApi(page)
  const project = await api.create("/projects/", { name: "Support queue" })
  const bot = await api.create("/bot-users/", {
    name,
    scope: {
      project_ids: [project.id],
      permissions: {
        create_tasks: true,
        read_tasks: true,
        update_tasks: true,
        delete_tasks: true,
      },
    },
  })
  const { token } = await api.create(`/bot-users/${bot.id}/token`)
  const headers = { Authorization: `Bearer ${token}` }
  return {
    file: async (title: string): Promise<{ id: string }> => {
      const response = await page.request.post(`${api.url}/tasks/`, {
        headers,
        data: { title, project_id: project.id },
      })
      expect(response.ok()).toBe(true)
      return response.json()
    },
    remove: async (id: string) => {
      const response = await page.request.delete(`${api.url}/tasks/${id}`, {
        headers,
      })
      expect(response.ok()).toBe(true)
    },
    assign: async (id: string, assigneeId: string) => {
      const response = await page.request.patch(`${api.url}/tasks/${id}`, {
        headers,
        data: { assignee_id: assigneeId },
      })
      expect(response.ok()).toBe(true)
    },
    id: bot.id as string,
  }
}

test("A Changes line that names the reader waits for them, never saying someone first", async ({
  page,
}) => {
  await newUser(page)
  const api = await userApi(page)
  const me = await (await api.get("/users/me")).json()
  const bot = await botWithProject(page, "Triage agent")
  const task = await bot.file("Sort the invoices")
  await bot.assign(task.id, bot.id)
  await bot.assign(task.id, me.id)
  // The reader answers last, as on a hard reload where the activity log is
  // quicker than /users/me.
  await page.route(
    (url) => url.pathname === "/api/v1/users/me",
    async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1500))
      await route.fallback()
    },
  )
  await page.goto("/")

  const lines = changesLog(page)
    .getByRole("listitem")
    .filter({ hasText: "Sort the invoices" })
  await expect(lines.first()).toBeVisible()
  // Read once, the moment the log is drawn, without waiting for it to
  // change: the line already names the reader, and nothing says "someone".
  const drawn = (await changesLog(page).textContent()) ?? ""
  expect(drawn).toMatch(/assigned.*Sort the invoices.*to you/i)
  expect(drawn).not.toContain("someone")
})

test("Changes lists the bot users' entries newest first, folds the reader's own into one line, and has Restore on deletions", async ({
  page,
}) => {
  await newUser(page)
  const api = await userApi(page)
  const mine = await api.create("/tasks/", { title: "Renew the domain" })
  const bot = await botWithProject(page, "Triage agent")
  const banner = await bot.file("Old staging banner")
  await bot.file("Migrate the marketing pages")
  await bot.remove(banner.id)
  expect((await api.delete(`/tasks/${mine.id}`)).ok()).toBe(true)
  await page.goto("/")

  const log = changesLog(page)
  // A first visit has no last one: the window is everything so far, and the
  // count is the bot users' alone.
  await expect(log.getByRole("heading", { level: 2 })).toHaveText(
    /^Changes\s*3\s*so far$/,
  )
  const lines = log.getByRole("listitem")
  // The actor first, then what they did, newest first. Only bot users.
  await expect(lines).toHaveText([
    /Triage agent\s*deleted Old staging banner\s*Restore$/i,
    /Triage agent\s*created Migrate the marketing pages/i,
    /Triage agent\s*created Old staging banner/i,
  ])
  await expect(log.getByRole("button", { name: /^Restore/ })).toHaveCount(1)
  await expect(
    log.getByRole("link", { name: "Migrate the marketing pages" }),
  ).toBeVisible()

  // The reader's own three changes (the project, the task, its deletion) are
  // one muted line after the list, a link into the log narrowed to You.
  const own = log.getByRole("link", { name: /3 changes of yours/ })
  await expect(own).toBeVisible()
  await expect(own.locator("xpath=..")).toHaveText(/^and 3 changes of yours/)
  expect(
    await own.evaluate(
      (node) => getComputedStyle(node.parentElement ?? node).color,
    ),
  ).not.toBe(
    await lines.first().evaluate((node) => getComputedStyle(node).color),
  )

  // In the dark theme too. A reload is the same visit, so the log holds.
  await page.evaluate(() => localStorage.setItem("vite-ui-theme", "dark"))
  await page.reload()
  await expect(lines).toHaveCount(3)
  expect(
    await page.evaluate(
      () => getComputedStyle(document.documentElement).colorScheme,
    ),
  ).toBe("dark")

  // Restore is inline: no dialog between the line and what it brings back.
  await lines
    .nth(0)
    .getByRole("button", { name: "Restore Old staging banner" })
    .click()
  await expect(page.getByText("“Old staging banner” restored")).toBeVisible()
  await expect(log.getByRole("button", { name: /^Restore/ })).toHaveCount(0)
  // Restoring is the reader's own change: the folded line counts it.
  await expect(
    log.getByRole("link", { name: /4 changes of yours/ }),
  ).toBeVisible()

  await log.getByRole("link", { name: /4 changes of yours/ }).click()
  await expect(page).toHaveURL(/\/activity\?.*actor=me/)
})

test("Changes with only the reader's own changes says so in one quiet line", async ({
  page,
}) => {
  await newUser(page)
  const api = await userApi(page)
  await api.create("/tasks/", { title: "Renew the domain" })
  await page.goto("/")

  const log = changesLog(page)
  await expect(log.getByRole("listitem")).toHaveCount(0)
  await expect(log).toContainText("Nothing from your bot users so far.")
  await expect(
    log.getByRole("link", { name: /1 change of yours/ }),
  ).toBeVisible()
  await expect(log.getByRole("link", { name: "Full log" })).toBeVisible()
  await expect(
    page.getByText("No bot user has changed anything yet."),
  ).toBeVisible()
})

test("An empty Changes log says so and points at bot users", async ({
  page,
}) => {
  await newUser(page)
  await page.goto("/")
  const log = changesLog(page)
  await expect(log).toContainText("Nothing has happened yet.")
  await expect(log.getByRole("link", { name: "Full log" })).toBeVisible()
  await log.getByRole("link", { name: "bot users", exact: true }).click()
  await expect(page).toHaveURL(/\/bots/)
})

test.describe("on a phone", () => {
  test.use({
    viewport: { width: 375, height: 812 },
    hasTouch: true,
    isMobile: true,
  })

  test("The date, then the bands, with no capture line on the page and no sideways scroll", async ({
    page,
  }) => {
    await newUser(page)
    await seed(page, [
      {
        title: "A task with a long enough title to need the whole line",
        due_date: day(-1),
      },
      { title: "Due now", due_date: day(0) },
    ])
    await page.goto("/")
    // Measured once the bands have arrived: their skeleton draws the same
    // headings, and a box read off it is gone by the next assertion.
    await expect(
      page.getByRole("link", { name: "Due now" }).first(),
    ).toBeVisible()

    const top = async (locator: Locator) =>
      (await locator.boundingBox())?.y ?? Number.NaN
    const date = await top(page.getByRole("heading", { level: 1 }))
    const overdue = await top(page.getByRole("heading", { name: /^Overdue/ }))
    const today = await top(page.getByRole("heading", { name: /^Today/ }))
    // The page carries no line on a phone: the bar's add control raises the
    // capture sheet instead (FR-06.15).
    await expect(
      page.getByRole("combobox", { name: "Add a task" }),
    ).toHaveCount(0)
    expect(date).toBeLessThan(overdue)
    expect(overdue).toBeLessThan(today)

    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    )
    expect(overflow).toBeLessThanOrEqual(0)
  })

  test("A Changes line keeps time and actor on one line, the sentence beneath", async ({
    page,
  }) => {
    await newUser(page)
    const bot = await botWithProject(page, "Research agent")
    const title =
      "Summarise the three trackers and the long discussion that followed"
    await bot.file(title)
    await page.goto("/")

    const line = changesLog(page).getByRole("listitem").first()
    const box = async (locator: Locator) => {
      const found = await locator.boundingBox()
      if (!found) throw new Error("not laid out")
      return found
    }
    const time = await box(line.locator("time"))
    const actor = await box(line.getByRole("link", { name: "Research agent" }))
    const task = await box(line.getByRole("link", { name: title }))
    expect(Math.abs(time.y - actor.y)).toBeLessThan(8)
    expect(task.y).toBeGreaterThanOrEqual(actor.y + actor.height - 1)
    // The task's name wraps whole onto the next line rather than being cut.
    await expect(line).toContainText(title)
    expect(
      await line.evaluate((node) => node.scrollWidth <= node.clientWidth),
    ).toBe(true)
  })
})

test("A section that cannot load says so and leaves the rest of the page", async ({
  page,
}) => {
  await newUser(page)
  // The activity log refuses. The Changes log and the sentence's second
  // half read it; the bands do not.
  let refuse = true
  await page.route(
    (url) => url.pathname === "/api/v1/activity-log/",
    (route) =>
      refuse
        ? route.fulfill({ status: 404, json: { detail: "Not found" } })
        : route.fallback(),
  )
  await page.goto("/")

  // The sentence under the date loses its half about the bot users; the
  // bands, which read only tasks, stand.
  const alerts = page.getByRole("alert")
  await expect(alerts).toHaveText(["Changes could not be loaded. Try again"])
  await expect(page.getByText("Nothing needs you today.")).toBeVisible()
  await expect(page.getByText(/Your bot users/)).toHaveCount(0)

  refuse = false
  await alerts.getByRole("button", { name: "Try again" }).click()
  await expect(alerts).toHaveCount(0)
  await expect(page.getByRole("heading", { name: /^Changes/ })).toBeVisible()
})
