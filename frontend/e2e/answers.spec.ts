import { expect, test } from "@playwright/test"

import { applyAs, careersPathOf, createJob, newAdmin } from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("a recruiter adds questions and invites a candidate to answer them", async ({
  page,
  browser,
}) => {
  await newAdmin(page, uniqueEmail("answers"), "Answers E2E", "Ana Pérez")
  const jobId = await createJob(page, "Data Engineer", true)

  await page.goto(`/jobs/${jobId}`)
  await page.getByRole("button", { name: "Add question" }).click()
  await page
    .getByRole("textbox", { name: "Question 1" })
    .fill("Tell us about a pipeline you're proud of.")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved.")).toBeVisible()

  const careersPath = await careersPathOf(page)
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email: uniqueEmail("lucia"),
  })

  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const panel = page.getByRole("dialog", { name: "Lucía Torres" })
  await panel.getByRole("tab", { name: "Interviews" }).click()
  await expect(panel.getByText("Not invited to answer yet.")).toBeVisible()
  await panel.getByRole("button", { name: "Invite to answer" }).click()
  await expect(panel.getByText(/sent the link/)).toBeVisible()
  await expect(
    panel.getByText("Tell us about a pipeline you're proud of.")
  ).toBeVisible()

  // The card on the board says so too.
  await page.keyboard.press("Escape")
  await expect(page.getByText("Questions sent")).toBeVisible()
})
