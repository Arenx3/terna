import { expect, test } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail } from "./mailpit.ts"

test("the terna: finalists side by side, shared, decided, and everyone else closed", async ({
  page,
  browser,
}) => {
  test.setTimeout(240_000)
  await newAdmin(page, uniqueEmail("terna"), "Terna E2E", "Ana Pérez")
  const jobId = await createJob(page, "Corporate Lawyer", true)
  const careersPath = await careersPathOf(page)
  for (const [name, slug] of [
    ["Lucía Torres", "lucia"],
    ["Mario Ruiz", "mario"],
    ["Inés Vega", "ines"],
  ]) {
    await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
      name,
      email: uniqueEmail(slug),
    })
  }

  // From the profile: Lucía into the terna.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const profile = page.getByRole("dialog", { name: "Lucía Torres" })
  await profile.getByRole("button", { name: "Add to the terna" }).click()
  await expect(profile.getByText("Finalist 1 of 1")).toBeVisible()
  await page.keyboard.press("Escape")

  // From the terna: Mario, then a note on Lucía.
  await page.goto(`/jobs/${jobId}/terna`)
  await expect(
    page.getByRole("heading", { name: "Corporate Lawyer" })
  ).toBeVisible()
  await expect(
    page.getByText("Draft: only recruiting sees it until it's shared.")
  ).toBeVisible()
  await page.getByRole("button", { name: "Add finalist" }).click()
  await page.getByRole("menuitem", { name: /Mario Ruiz/ }).click()
  const table = page.getByRole("table", { name: /Comparing 2 finalists/ })
  await expect(
    table.getByRole("columnheader", { name: /Mario Ruiz/ })
  ).toBeVisible()
  const note = table.getByRole("textbox", { name: "Note about Lucía Torres" })
  await note.fill("Strongest on contract review.")
  await note.blur()
  await expect(page.getByRole("button", { name: "Add finalist" })).toBeEnabled()
  await page.reload()
  await expect(
    page.getByRole("textbox", { name: "Note about Lucía Torres" })
  ).toHaveValue("Strongest on contract review.")
  await expectNoAccessibilityViolations(page)

  // Sharing makes a signed link that opens the same terna.
  await page.getByRole("button", { name: "Share", exact: true }).click()
  const share = page.getByRole("dialog", { name: "Share the terna" })
  await share.getByRole("button", { name: "30 days" }).click()
  await share.getByRole("button", { name: "Create link" }).click()
  const link = await share.getByLabel("Link to the terna").inputValue()
  expect(link).toMatch(/\/terna\/[^/]+$/)
  await share.getByRole("button", { name: "Done" }).click()
  await page.goto(new URL(link).pathname)
  await expect(
    page.getByRole("heading", { name: "Corporate Lawyer" })
  ).toBeVisible()
  await expect(
    page.getByText(/Ana Pérez shared it with the job's team/)
  ).toBeVisible()
  // A link someone made up opens nothing.
  await page.goto("/terna/not-a-real-link")
  await expect(
    page.getByRole("heading", { name: "We couldn't find this terna" })
  ).toBeVisible()

  // The decision: Lucía, with the reason; Mario gets the closing message, Inés doesn't.
  await page.goto(`/jobs/${jobId}/terna`)
  await page.getByRole("button", { name: "Decide" }).click()
  const decide = page.getByRole("dialog", { name: "Choose the person" })
  await decide.getByRole("radio", { name: "Lucía Torres" }).check()
  await decide
    .getByLabel("Why?")
    .fill("Best contract review in the panel, and the clearest writing.")
  await decide.getByRole("button", { name: "Next" }).click()
  const close = page.getByRole("dialog", { name: "Close the process" })
  await expect(
    close.getByText("2 people are still in the process")
  ).toBeVisible()
  await close
    .getByRole("group", { name: "Closing for Inés Vega" })
    .getByRole("button", { name: "No message" })
    .click()
  await expect(close.getByLabel("Subject")).not.toBeEmpty()
  await expect(
    close.getByText(
      "1 person will get the closing message; 1 will be closed without one."
    )
  ).toBeVisible()
  await expectNoAccessibilityViolations(page)
  await close.getByRole("button", { name: "Decide and close" }).click()

  const decision = page.getByRole("region", { name: "Decision" })
  await expect(decision).toContainText("Ana Pérez chose Lucía Torres")
  await expect(decision).toContainText(
    "1 with a closing message · 1 closed without one"
  )
  await expect(page.getByRole("button", { name: "Decide" })).toHaveCount(0)

  // The board follows: Lucía hired, the others out of the process.
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByRole("region", { name: /^Hired/ })).toContainText(
    "Lucía Torres"
  )
  const rejected = page.getByRole("region", { name: /^Rejected/ })
  await expect(rejected).toContainText("Mario Ruiz")
  await expect(rejected).toContainText("Inés Vega")

  // On paper: only the terna, no workspace around it.
  await page.goto(`/jobs/${jobId}/terna`)
  await page.emulateMedia({ media: "print" })
  await expect(page.getByRole("button", { name: "Print" })).toBeHidden()
  await expect(page.getByText("Lucía Torres").first()).toBeVisible()
})
