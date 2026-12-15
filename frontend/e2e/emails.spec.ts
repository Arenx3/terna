import { expect, test } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

test("the company writes its rejection email, and a rejected candidate gets it", async ({
  page,
  browser,
}) => {
  await newAdmin(page, uniqueEmail("emails"), "Emails E2E", "Ana Pérez")
  const jobId = await createJob(page, "Payroll Analyst", true)
  const candidate = uniqueEmail("lucia")
  await applyAs(browser, `${await careersPathOf(page)}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email: candidate,
  })

  // The template is a stack of boxes: one paragraph each.
  await page.goto("/settings/emails?kind=rejection")
  await page.getByRole("tab", { name: "English" }).click()
  const editor = page.getByRole("tabpanel", { name: "English" })
  const subject = editor.getByRole("textbox", { name: "Subject" })
  const first = editor.getByRole("textbox", { name: "Paragraph 1" })
  const removeSecond = editor.getByRole("button", { name: "Remove block 2" })
  while (await removeSecond.count()) await removeSecond.click()

  // Data typed by hand that Terna doesn't know can't be saved.
  await first.fill("Hi {{ candidate.first_name }}, {{ candidate.salary }}")
  await subject.click()
  await expect(
    editor.getByText("Terna can't fill in candidate.salary here. Remove it.")
  ).toBeVisible()
  await expect(editor.getByRole("button", { name: "Save" })).toBeDisabled()
  await expectNoAccessibilityViolations(page)

  // Details go in as chips: click one where the text needs it.
  await subject.fill("About ")
  await editor.getByRole("button", { name: "Job title" }).click()
  await first.fill("Hi ")
  await editor.getByRole("button", { name: "First name" }).click()
  await page.keyboard.type(", thank you for applying to ")
  await editor.getByRole("button", { name: "Job title" }).click()
  await page.keyboard.type(". We went another way this time.")
  // Enter starts a new box.
  await page.keyboard.press("Enter")
  await page.keyboard.type("Best of luck.")
  await expect(editor.getByRole("textbox", { name: "Paragraph 2" })).toHaveText(
    "Best of luck."
  )
  await editor.getByRole("button", { name: "Save" }).click()
  await expect(editor.getByText("Saved.")).toBeVisible()

  // Rejecting from the board offers that email; send it right away.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("button", { name: "Actions for Lucía Torres" }).click()
  await page.getByRole("menuitem", { name: "Rejected", exact: true }).click()
  const dialog = page.getByRole("alertdialog", { name: "Reject Lucía Torres?" })
  await expect(
    dialog.getByRole("checkbox", { name: /Also send the rejection email/ })
  ).toBeChecked()
  await dialog.getByRole("combobox", { name: "When" }).click()
  await page.getByRole("option", { name: "Now" }).click()
  await dialog.getByRole("button", { name: "Reject" }).click()

  const email = await waitForEmail(candidate, /About Payroll Analyst/)
  // Each box is its own paragraph.
  expect(email.text.replace(/\r\n/g, "\n")).toContain(
    "Hi Lucía, thank you for applying to Payroll Analyst. We went another way this time.\n\nBest of luck."
  )

  // And it's on the candidate's record.
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const panel = page.getByRole("dialog", { name: "Lucía Torres" })
  await panel.getByRole("tab", { name: "Emails" }).click()
  // In the Emails tab: the timeline mentions the same email in Activity.
  const sent = panel
    .getByRole("tabpanel", { name: "Emails" })
    .getByRole("listitem")
    .filter({ hasText: "About Payroll Analyst" })
  await expect(async () => {
    await panel.getByRole("tab", { name: "Activity" }).click()
    await panel.getByRole("tab", { name: "Emails" }).click()
    await expect(sent).toContainText("Sent", { timeout: 2_000 })
  }).toPass({ timeout: 20_000 })
})
