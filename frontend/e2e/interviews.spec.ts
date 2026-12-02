import { expect, test } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

const JOB = "Platform Engineer"

function portalLink(text: string): string {
  const match = text.match(/https?:\/\/\S+(\/portal\/\S+)/)
  if (!match) throw new Error(`No portal link in:\n${text}`)
  return match[1]
}

test("a candidate picks an interview time the whole panel has free", async ({
  page,
  browser,
}) => {
  test.setTimeout(240_000)
  const admin = uniqueEmail("interviews")
  await newAdmin(page, admin, "Interviews E2E", "Ana Pérez")

  // Ana says when she can interview: mornings, every day.
  await page.goto("/availability")
  await expect(
    page.getByRole("heading", { level: 1, name: "Your availability" })
  ).toBeVisible()
  for (const day of [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
  ]) {
    await page.getByRole("button", { name: `Add ${day}` }).click()
  }
  await expectNoAccessibilityViolations(page)
  await page.getByRole("button", { name: "Save hours" }).click()
  await expect(page.getByText("Saved.")).toBeVisible()

  const jobId = await createJob(page, JOB, true)
  const careersPath = await careersPathOf(page)
  const email = uniqueEmail("lucia")
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email,
  })

  // From her profile, an interview with Ana on the panel.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const profile = page.getByRole("dialog", { name: "Lucía Torres" })
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await profile.getByRole("button", { name: "Schedule interview" }).click()
  const ask = page.getByRole("dialog", { name: "Interview with Lucía Torres" })
  await ask
    .getByRole("textbox", { name: "Video call link" })
    .fill("https://meet.example/terna-e2e")
  await expect(ask.getByRole("checkbox", { name: /Ana Pérez/ })).toBeChecked()
  await expectNoAccessibilityViolations(page)
  await ask.getByRole("button", { name: "Send times" }).click()
  await expect(
    profile.getByText("Waiting for them to pick a time")
  ).toBeVisible()
  await expect(profile.getByText(/times? open to pick/)).toBeVisible()

  // She gets a link, and picks a time in her portal.
  const invitation = await waitForEmail(email, /Pick a time for your interview/)
  const context = await browser.newContext({ locale: "en-US" })
  const candidate = await context.newPage()
  await candidate.goto(portalLink(invitation.text))
  const pick = candidate.getByRole("region", {
    name: /Pick a time for your interview/,
  })
  const firstTime = pick.getByRole("group").first().getByRole("button").first()
  await expect(firstTime).toBeVisible()
  await expectNoAccessibilityViolations(candidate)
  await firstTime.click()
  await pick.getByRole("button", { name: /^Book: / }).click()

  const booked = candidate.getByRole("region", { name: /^Your interview/ })
  await expect(booked).toBeVisible()
  await expect(
    booked.getByRole("link", { name: "https://meet.example/terna-e2e" })
  ).toBeVisible()
  await expect(
    booked.getByRole("link", { name: "Add to my calendar" })
  ).toHaveAttribute("href", /\/calendar\/$/)

  // Both get the invitation for their calendar.
  await waitForEmail(email, /Interview confirmed/)
  await waitForEmail(admin, /Interview scheduled/)
  await page.reload()
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await expect(profile.getByText("Scheduled", { exact: true })).toBeVisible()

  // Called off: the time is freed, and her calendar hears it.
  await profile.getByRole("button", { name: "Cancel interview" }).click()
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Cancel interview" })
    .click()
  await expect(profile.getByText("Cancelled", { exact: true })).toBeVisible()
  await waitForEmail(email, /is cancelled/)
  await candidate.reload()
  await expect(booked).toHaveCount(0)
  await context.close()
})
