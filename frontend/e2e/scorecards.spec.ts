import { expect, test } from "@playwright/test"

import { interviewsHappened } from "./backend.ts"
import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

const JOB = "Data Engineer"

function portalLink(text: string): string {
  const match = text.match(/https?:\/\/\S+(\/portal\/\S+)/)
  if (!match) throw new Error(`No portal link in:\n${text}`)
  return match[1]
}

test("after the interview, the interviewer scores each competency in writing", async ({
  page,
  browser,
}) => {
  test.setTimeout(240_000)
  await newAdmin(page, uniqueEmail("scorecards"), "Scorecards E2E", "Ana Pérez")
  await page.goto("/availability")
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
    await page.getByRole("button", { name: `Add ${day}` }).click()
  }
  await page.getByRole("button", { name: "Save hours" }).click()
  await expect(page.getByText("Saved.")).toBeVisible()

  // What the job's interviews judge: its requirement, and one more.
  const jobId = await createJob(page, JOB, true)
  await page.goto(`/jobs/${jobId}`)
  const competencies = page.getByRole("region", {
    name: "Interview competencies",
  })
  await competencies
    .getByRole("button", { name: "Start from the requirements" })
    .click()
  await competencies.getByRole("button", { name: "Add competency" }).click()
  await competencies
    .getByRole("textbox", { name: "Competency 2", exact: true })
    .fill("Communication")
  await competencies.getByRole("button", { name: "Save competencies" }).click()
  await expect(competencies.getByText("Saved.")).toBeVisible()

  // Lucía applies, gets an interview with Ana, and books it.
  const careersPath = await careersPathOf(page)
  const email = uniqueEmail("lucia")
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email,
  })
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const profile = page.getByRole("dialog", { name: "Lucía Torres" })
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await profile.getByRole("button", { name: "Schedule interview" }).click()
  await page
    .getByRole("dialog", { name: "Interview with Lucía Torres" })
    .getByRole("button", { name: "Send times" })
    .click()
  const invitation = await waitForEmail(email, /Pick a time for your interview/)
  const context = await browser.newContext({ locale: "en-US" })
  const candidate = await context.newPage()
  await candidate.goto(portalLink(invitation.text))
  await candidate.getByRole("group").first().getByRole("button").first().click()
  await candidate.getByRole("button", { name: /^Book: / }).click()
  await expect(
    candidate.getByRole("region", { name: /^Your interview/ })
  ).toBeVisible()
  await context.close()

  // The interview happens; the board counts the scorecard it's owed.
  expect(interviewsHappened(email)).toBe("1")
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByText("Live", { exact: true })).toBeVisible()
  await expect(page.getByText("0 of 1 scorecards sent")).toBeAttached()

  await page.getByRole("link", { name: "Lucía Torres" }).click()
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await profile.getByRole("button", { name: "Fill in my scorecard" }).click()
  const form = page.getByRole("dialog", { name: /^Scorecard:/ })
  await expect(form.getByRole("radiogroup")).toHaveCount(2)
  await expectNoAccessibilityViolations(page)

  // Every score needs its reason.
  for (const group of await form.getByRole("radiogroup").all()) {
    await group.getByText("Meets").click()
  }
  await form.getByText("Yes", { exact: true }).click()
  await form.getByRole("button", { name: "Send scorecard" }).click()
  await expect(
    form.getByText("Back the score with what you saw.").first()
  ).toBeVisible()
  await form
    .getByRole("textbox", { name: "Why, for Contract law" })
    .fill("Explained a share purchase agreement clause by clause.")
  await form
    .getByRole("textbox", { name: "Why, for Communication" })
    .fill("Clear and concise with a non-lawyer.")
  await form.getByRole("button", { name: "Send scorecard" }).click()
  await expect(form).toHaveCount(0)

  // In: the panel's view shows it with its evidence, and the board counts it, live.
  await expect(profile.getByText("What the panel said")).toBeVisible()
  await expect(
    profile.getByText("Clear and concise with a non-lawyer.")
  ).toBeVisible()
  await expect(
    profile.getByText("The whole panel sent their scorecards.")
  ).toBeVisible()
  await expect(page.getByText("1 of 1 scorecards sent")).toBeAttached({
    timeout: 10_000,
  })
})
