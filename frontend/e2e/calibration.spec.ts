import { expect, test } from "@playwright/test"

import { panelHistory } from "./backend.ts"
import {
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("someone who scores a point below the panel shows it, with the scores behind it", async ({
  page,
}) => {
  test.setTimeout(120_000)
  await newAdmin(
    page,
    uniqueEmail("calibration"),
    "Calibration E2E",
    "Ana Pérez"
  )
  await page.goto("/calibration")
  await expect(
    page.getByText(
      "No scorecards sent alongside someone else on the panel yet."
    )
  ).toBeVisible()

  const jobId = await createJob(page, "Backend Engineer", true)
  expect(panelHistory(jobId, uniqueEmail("diego"))).toBe("6")

  await page.goto("/calibration")
  const chart = page.getByRole("main")
  const diego = chart.getByRole("listitem").filter({ hasText: "Diego Ramírez" })
  await expect(diego.getByText("-1.0", { exact: true })).toBeVisible()
  const ana = chart.getByRole("listitem").filter({ hasText: "Ana Pérez" })
  await expect(ana.getByText("+1.0", { exact: true })).toBeVisible()
  await expectNoAccessibilityViolations(page)

  // Behind the number, every score beside the panel's, each one openable.
  await diego.getByRole("button", { name: "Diego Ramírez" }).click()
  await expect(diego.getByText("12 scores, across 6 candidates.")).toBeVisible()
  const table = diego.getByRole("table", {
    name: "Diego Ramírez's scores against the panel",
  })
  await expect(table.getByRole("row")).toHaveCount(13)
  await expectNoAccessibilityViolations(page)
  await table.getByRole("link").first().click()
  await expect(page).toHaveURL(/\/candidates\/\d+\?tab=interviews$/)
  await expect(page.getByRole("tab", { name: "Interviews" })).toHaveAttribute(
    "aria-selected",
    "true"
  )
})
