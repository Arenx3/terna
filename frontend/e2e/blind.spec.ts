import { expect, test } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("a blind review hides who the candidate is until someone reveals them", async ({
  page,
  browser,
}) => {
  await newAdmin(page, uniqueEmail("blind"), "Blind E2E", "Ana Pérez")
  const jobId = await createJob(page, "Data Engineer", true)

  // Turned on in the job's settings.
  await page.goto(`/jobs/${jobId}`)
  await page.getByRole("checkbox", { name: /Review candidates blind/ }).check()
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved.")).toBeVisible()

  const careersPath = await careersPathOf(page)
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email: uniqueEmail("lucia"),
  })

  await page.goto(`/jobs/${jobId}/candidates`)
  const card = page.getByRole("link", { name: /^Candidate #[0-9A-F]{4}$/ })
  await expect(card).toBeVisible()
  await expect(page.getByText("Lucía Torres")).toHaveCount(0)

  await card.click()
  const panel = page.getByRole("dialog", { name: /^Candidate #/ })
  await expect(panel.getByText(/Blind review: name, contact/)).toBeVisible()
  await panel.getByRole("tab", { name: "Résumé" }).click()
  const header = panel.getByRole("region", { name: "Header" })
  await expect(header.getByText("name", { exact: true })).toBeVisible({
    timeout: 30_000,
  })
  await expect(panel.getByText("Lucía Torres")).toHaveCount(0)
  await expect(panel.getByRole("button", { name: "Download" })).toHaveCount(0)
  await expectNoAccessibilityViolations(page)

  // Revealing takes a reason, and then everyone sees who they are.
  await panel.getByRole("button", { name: "Reveal" }).click()
  const confirm = page.getByRole("button", { name: "Reveal candidate" })
  await expect(confirm).toBeDisabled()
  await page
    .getByRole("textbox", { name: "Reason" })
    .fill("Moving to interviews: we need to call her.")
  await confirm.click()
  await expect(
    page.getByRole("heading", { name: "Lucía Torres" })
  ).toBeVisible()
  await expect(page.getByText(/Revealed by Ana Pérez/)).toBeVisible()
})
