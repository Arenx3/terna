import { expect, test } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("analytics count what happened, by source, with a table for every chart", async ({
  page,
  browser,
}) => {
  test.setTimeout(180_000)
  await newAdmin(page, uniqueEmail("analytics"), "Analytics E2E", "Ana Pérez")
  const jobId = await createJob(page, "Payroll Specialist", true)
  const careersPath = await careersPathOf(page)
  // One from a link shared on LinkedIn, one straight from the careers page.
  await applyAs(browser, `${careersPath}/jobs/${jobId}?utm_source=linkedin`, {
    name: "Lucía Torres",
    email: uniqueEmail("lucia"),
  })
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Mario Ruiz",
    email: uniqueEmail("mario"),
  })

  // Lucía moves on to an interview.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("button", { name: "Actions for Lucía Torres" }).click()
  await page.getByRole("menuitem", { name: "Interview", exact: true }).click()
  await expect(page.getByRole("region", { name: /^Interview/ })).toContainText(
    "Lucía Torres"
  )

  await page.getByRole("link", { name: "Analytics" }).click()
  await expect(page).toHaveURL(/\/analytics$/)
  // The worker updates the tables from the events: give it a moment.
  await expect(async () => {
    await page.reload()
    const funnel = page.getByRole("figure", {
      name: "Conversion between stages",
    })
    // Reaching an interview counts as having passed screening too.
    await expect(
      funnel.getByRole("row", { name: "Interview 1 100%" })
    ).toBeAttached({ timeout: 2_000 })
    await expect(
      funnel.getByRole("row", { name: "Screening 1 50%" })
    ).toBeAttached()
  }).toPass({ timeout: 30_000 })

  const tiles = page.getByRole("definition")
  await expect(tiles.filter({ hasText: /^2$/ })).toHaveCount(1)

  // Every chart has its table, on screen with one click.
  const sources = page.getByRole("figure", { name: "Results by source" })
  await sources.getByRole("button", { name: "Show table" }).click()
  const table = sources.getByRole("table", { name: "Results by source" })
  await expect(table).toBeVisible()
  await expect(
    table.getByRole("row", { name: "LinkedIn 1 1 0 0%" })
  ).toBeVisible()
  await expect(
    table.getByRole("row", { name: "Careers page 1 0 0 0%" })
  ).toBeVisible()
  for (const name of ["Conversion between stages", "Time in each stage"]) {
    await expect(
      page.getByRole("figure", { name }).getByRole("table")
    ).toBeAttached()
  }
  // Nobody was asked questions: said so, instead of an empty chart.
  await expect(
    page
      .getByRole("figure", { name: "Response by format" })
      .getByText("Nobody was invited to answer questions in this period.")
  ).toBeVisible()
  await expectNoAccessibilityViolations(page)

  // The period and the job live in the address.
  await page.getByRole("button", { name: "30 days" }).click()
  await expect(page).toHaveURL(/days=30/)
  await page.getByLabel("Job").click()
  await page.getByRole("option", { name: "Payroll Specialist" }).click()
  await expect(page).toHaveURL(new RegExp(`job=${jobId}`))
  await page.reload()
  await expect(page.getByRole("button", { name: "30 days" })).toHaveAttribute(
    "aria-pressed",
    "true"
  )
  await expect(page.getByLabel("Job")).toContainText("Payroll Specialist")

  // An admin can turn the waiting alerts off.
  const waiting = page.getByRole("region", { name: "Waiting on the team" })
  await waiting.getByLabel("Alert after (days)").fill("0")
  await waiting.getByRole("button", { name: "Save" }).click()
  await expect(waiting.getByText("Alerts are off.")).toBeVisible()
})
