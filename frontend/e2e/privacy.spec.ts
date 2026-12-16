import { expect, test } from "@playwright/test"

import { purgeDue } from "./backend.ts"
import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("the company's notice, a legal hold, and a purge that leaves nothing behind", async ({
  page,
  browser,
}) => {
  test.setTimeout(180_000)
  await newAdmin(page, uniqueEmail("privacy"), "Privacy E2E", "Ana Pérez")
  const jobId = await createJob(page, "Compliance Analyst", true)
  const careersPath = await careersPathOf(page)

  // Until the company writes its own, candidates read Terna's notice.
  await page.goto(`${careersPath}/privacy`)
  await expect(page.getByText("Version 2026-11-25")).toBeVisible()

  await page.goto("/settings/privacy")
  await expect(
    page.getByRole("heading", { name: "Privacy", level: 1 })
  ).toBeVisible()
  await page
    .getByLabel("Spanish text")
    .fill("## Quiénes somos\nPrivacy E2E trata tus datos solo para reclutar.")
  await page
    .getByLabel("English text (optional)")
    .fill("## Who we are\nPrivacy E2E uses your data only to recruit.")
  await page.getByRole("button", { name: "Publish v1" }).click()
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Publish v1" })
    .click()
  await expect(
    page.getByText(/Version v1, published by Ana Pérez/)
  ).toBeVisible()
  await expectNoAccessibilityViolations(page)

  await page.goto(`${careersPath}/privacy`)
  await expect(page.getByText("Version v1")).toBeVisible()
  await expect(page.getByRole("heading", { name: "Who we are" })).toBeVisible()

  // Applying now accepts v1.
  const lucia = uniqueEmail("lucia")
  const mario = uniqueEmail("mario")
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email: lucia,
  })
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Mario Ruiz",
    email: mario,
  })

  // Mario is kept for a legal reason.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Mario Ruiz" }).click()
  const profile = page.getByRole("dialog", { name: "Mario Ruiz" })
  // Rare, so it waits in the profile's "More actions" menu.
  await profile.getByRole("button", { name: "More actions" }).click()
  await page
    .getByRole("menuitem", { name: "Keep Mario Ruiz for a legal reason" })
    .click()
  const hold = page.getByRole("dialog", { name: "Keep Mario Ruiz" })
  await hold.getByRole("button", { name: "Keep", exact: true }).click()
  await expect(hold.getByText("Write the legal reason.")).toBeVisible()
  await hold
    .getByLabel("Legal reason")
    .fill("Employment lawsuit, case 123/2026.")
  await hold.getByRole("button", { name: "Keep", exact: true }).click()
  await expect(
    profile.getByText("Employment lawsuit, case 123/2026.")
  ).toBeVisible()
  await page.keyboard.press("Escape")

  // A year and a month later, the purge takes Lucía and keeps Mario.
  expect(purgeDue(lucia)).toBe("1")
  expect(purgeDue(mario)).toBe("0")
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByRole("link", { name: "Mario Ruiz" })).toBeVisible()
  await expect(page.getByRole("link", { name: "Lucía Torres" })).toHaveCount(0)

  await page.goto("/settings/privacy")
  await expect(page.getByText("1 application purged")).toBeVisible()
  const held = page.getByRole("region", { name: "Kept for a legal reason" })
  await expect(held.getByText("Mario Ruiz")).toBeVisible()

  // The audit log keeps what happened, not who.
  await page.goto("/settings/audit?area=privacy")
  await expect(
    page.getByText("Terna purged the personal data of 1 application")
  ).toBeVisible()
  await page.goto("/settings/audit?area=application")
  await expect(page.getByText(/Lucía/)).toHaveCount(0)
  await expect(
    page.getByText(/someone whose data was purged/).first()
  ).toBeVisible()
})
