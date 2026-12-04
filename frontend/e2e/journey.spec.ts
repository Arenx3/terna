import { expect, test } from "@playwright/test"
import { fileURLToPath } from "node:url"

import { interviewsHappened, panelHistory, purgeDue } from "./backend.ts"
import {
  applyAs,
  careersPathOf,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

// The candidate's fake camera and microphone: a test pattern and a synthetic
// voice. Google Chrome, not the bundled Chromium: the team's player needs H.264.
const SPEECH = fileURLToPath(new URL("./fixtures/speech.wav", import.meta.url))
test.use({
  channel: "chrome",
  launchOptions: {
    args: [
      "--use-fake-ui-for-media-stream",
      "--use-fake-device-for-media-stream",
      `--use-file-for-fake-audio-capture=${SPEECH}`,
    ],
  },
})

const JOB = "Backend Engineer"
const QUESTION = "Tell us about a system you moved to production."

function linkTo(text: string, path: string): string {
  const match = text.match(new RegExp(`https?://\\S+(${path}\\S+)`))
  if (!match) throw new Error(`No ${path} link in:\n${text}`)
  return match[1]
}

/**
 * The hiring journey of docs/vision.md, step by step, in one company made for it:
 * from opening a job to the purge of those not chosen.
 */
test("the hiring journey: from opening a job to closing it", async ({
  page,
  browser,
}) => {
  test.setTimeout(900_000)
  const admin = uniqueEmail("journey")
  await newAdmin(page, admin, "Journey E2E", "Ana Pérez")
  await page.goto("/availability")
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
    await page.getByRole("button", { name: `Add ${day}` }).click()
  }
  await page.getByRole("button", { name: "Save hours" }).click()
  await expect(page.getByText("Saved.")).toBeVisible()

  // 1. Open a job: requirements, a screening question, competencies.
  await page.goto("/jobs/new")
  await page.getByLabel("Job title").fill(JOB)
  await page.getByLabel("Location").fill("Monterrey, NL")
  const requirement = page.getByRole("textbox", { name: "New requirement" })
  await requirement.fill("Python")
  await requirement.press("Enter")
  await page.getByRole("button", { name: "Save draft" }).click()
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/)
  const jobId = page.url().split("/").at(-1) ?? ""
  await page.getByRole("button", { name: "Add question" }).click()
  await page.getByRole("textbox", { name: "Question 1" }).fill(QUESTION)
  await page.getByLabel("Prep (s)").fill("3")
  await page.getByLabel("Max (s)").fill("15")
  await page.getByRole("button", { name: "Save draft" }).click()
  await expect(page.getByText("Changes saved.")).toBeVisible()
  const competencies = page.getByRole("region", {
    name: "Interview competencies",
  })
  await competencies
    .getByRole("button", { name: "Start from the requirements" })
    .click()
  await competencies.getByRole("button", { name: "Save competencies" }).click()
  await expect(competencies.getByText("Saved.")).toBeVisible()

  // 2. Publish: on the careers page, with JobPosting structured data.
  await page.getByRole("button", { name: "Publish" }).click()
  await expect(page.getByText("Open", { exact: true }).first()).toBeVisible()
  const careersPath = await careersPathOf(page)
  await page.goto(`${careersPath}/jobs/${jobId}`)
  await expect(page.getByRole("heading", { name: JOB })).toBeVisible()
  const posting = await page
    .locator('script[type="application/ld+json"]')
    .textContent()
  expect(JSON.parse(posting ?? "{}")["@type"]).toBe("JobPosting")

  // 3. Apply: three people, each with a résumé and the privacy notice accepted.
  const lucia = uniqueEmail("lucia")
  const mario = uniqueEmail("mario")
  const ines = uniqueEmail("ines")
  for (const [name, email] of [
    ["Lucía Torres", lucia],
    ["Mario Ruiz", mario],
    ["Inés Vega", ines],
  ]) {
    await applyAs(browser, `${careersPath}/jobs/${jobId}`, { name, email })
  }
  await waitForEmail(lucia, /application/)

  // 4. Screen: the workers read each résumé and match it against the requirement.
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(
    page.getByRole("img", { name: /Must-haves: 1 of 1 met/ }).first()
  ).toBeVisible({ timeout: 180_000 })

  // 5. Review: the evidence behind the verdict, in her own words.
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  const profile = page.getByRole("dialog", { name: "Lucía Torres" })
  await profile.getByRole("tab", { name: "Screening" }).click()
  await expect(profile.locator("mark").first()).toBeVisible()

  // 6. Ask: she's invited to answer, and answers on video.
  await profile.getByRole("tab", { name: "Answers" }).click()
  await profile.getByRole("button", { name: "Invite to answer" }).click()
  await expect(profile.getByText(/sent the link/)).toBeVisible()
  const invitation = await waitForEmail(lucia, /questions/i)
  const recorder = await browser.newContext({
    permissions: ["camera", "microphone"],
  })
  const candidate = await recorder.newPage()
  await candidate.goto(linkTo(invitation.text, "/answers/"))
  await candidate.getByRole("button", { name: "Start" }).click()
  await candidate
    .getByRole("group", { name: "How do you want to answer?" })
    .getByText("Video")
    .click()
  await candidate.getByRole("button", { name: "Prepare and record" }).click()
  await candidate.getByRole("button", { name: "Start now" }).click()
  await candidate.waitForTimeout(6_000)
  await candidate.getByRole("button", { name: "Stop" }).click()
  await candidate.getByRole("button", { name: "Use this recording" }).click()
  await expect(candidate.getByText(/Recording saved/)).toBeVisible({
    timeout: 30_000,
  })
  await candidate.getByRole("button", { name: "Review and send" }).click()
  await candidate.getByRole("button", { name: "Send answers" }).click()
  await expect(
    candidate.getByRole("heading", { name: "Your answers were sent" })
  ).toBeVisible()
  await candidate.close()

  // 7. Listen: transcribed on the ml worker; searched, and shared as a clip.
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByText("Answered")).toBeVisible({ timeout: 30_000 })
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  await profile.getByRole("tab", { name: "Answers" }).click()
  const transcript = profile.getByRole("region", { name: "Transcript" })
  await expect(transcript).toBeVisible({ timeout: 300_000 })
  const longest = await transcript
    .locator("span[data-start]")
    .evaluateAll((spans) =>
      [
        ...new Set(
          spans.map((s) => (s.textContent ?? "").replace(/[^\p{L}]/gu, ""))
        ),
      ]
        .sort((a, b) => b.length - a.length)
        .slice(0, 3)
    )
  await page.goto(`/jobs/${jobId}/answers`)
  await page
    .getByRole("searchbox", { name: "Search what candidates said" })
    .fill(longest.join(" or "))
  const moment = page.locator("main a[href*='at=']").first()
  await expect(moment).toBeVisible({ timeout: 20_000 })
  await moment.click()
  const opened = page.getByRole("dialog", { name: "Lucía Torres" })
  await opened.locator("span[data-from]").nth(2).waitFor()
  await page.evaluate(() => {
    const words = document.querySelectorAll("[role=dialog] span[data-from]")
    const range = document.createRange()
    range.setStartBefore(words[0])
    range.setEndAfter(words[2])
    document.getSelection()?.removeAllRanges()
    document.getSelection()?.addRange(range)
  })
  const share = opened.getByRole("group", { name: "Share a clip" })
  await share.getByRole("button", { name: "7 days" }).click()
  await share.getByRole("button", { name: "Create link" }).click()
  await expect(share.getByRole("textbox", { name: "Clip link" })).toBeVisible()
  await page.keyboard.press("Escape")

  // 8. Interview: she picks a time; after it, the interviewer writes a scorecard.
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name: "Lucía Torres" }).click()
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await profile.getByRole("button", { name: "Schedule interview" }).click()
  await page
    .getByRole("dialog", { name: "Interview with Lucía Torres" })
    .getByRole("button", { name: "Send times" })
    .click()
  const times = await waitForEmail(lucia, /Pick a time for your interview/)
  const context = await browser.newContext({ locale: "en-US" })
  const person = await context.newPage()
  await person.goto(linkTo(times.text, "/portal/"))
  await person.getByRole("group").first().getByRole("button").first().click()
  await person.getByRole("button", { name: /^Book: / }).click()
  await expect(
    person.getByRole("region", { name: /^Your interview/ })
  ).toBeVisible()
  await waitForEmail(lucia, /Interview confirmed/)
  expect(interviewsHappened(lucia)).toBe("1")
  await page.reload()
  await profile.getByRole("tab", { name: "Interviews" }).click()
  await profile.getByRole("button", { name: "Fill in my scorecard" }).click()
  const form = page.getByRole("dialog", { name: /^Scorecard:/ })
  await form.getByRole("radiogroup").first().getByText("Exceeds").click()
  await form
    .getByRole("textbox", { name: "Why, for Python" })
    .fill("Walked through her Airflow pipelines and how she tested them.")
  await form.getByText("Strong yes", { exact: true }).click()
  await form.getByRole("button", { name: "Send scorecard" }).click()
  await expect(form).toHaveCount(0)
  await page.keyboard.press("Escape")

  // 9. Calibrate: a colleague who scores a point below the rest of the panel.
  expect(panelHistory(jobId, uniqueEmail("diego"))).toBe("6")
  await page.goto("/calibration")
  const diego = page
    .getByRole("main")
    .getByRole("listitem")
    .filter({ hasText: "Diego Ramírez" })
  await expect(diego.getByText("-1.0", { exact: true })).toBeVisible()

  // 10. Shortlist: finalists side by side, shared; the decision with its reason.
  await page.goto(`/jobs/${jobId}/terna`)
  for (const name of ["Lucía Torres", "Mario Ruiz"]) {
    await page.getByRole("button", { name: "Add finalist" }).click()
    await page.getByRole("menuitem", { name: new RegExp(name) }).click()
    await expect(
      page.getByRole("columnheader", { name: new RegExp(name) })
    ).toBeVisible()
  }
  await page.getByRole("button", { name: "Share", exact: true }).click()
  const sharing = page.getByRole("dialog", { name: "Share the terna" })
  await sharing.getByRole("button", { name: "Create link" }).click()
  await sharing.getByRole("button", { name: "Done" }).click()
  await page.getByRole("button", { name: "Decide" }).click()
  const decide = page.getByRole("dialog", { name: "Choose the person" })
  await decide.getByRole("radio", { name: "Lucía Torres" }).check()
  await decide
    .getByLabel("Why?")
    .fill("Strongest on Python in production, and her answer showed it.")
  await decide.getByRole("button", { name: "Next" }).click()

  // 11. Close: everyone else gets a respectful message now; analytics follow;
  // and when their time is up, their data is purged.
  const close = page.getByRole("dialog", { name: "Close the process" })
  await close.getByLabel("When").click()
  await page.getByRole("option", { name: "Now" }).click()
  await close.getByRole("button", { name: "Decide and close" }).click()
  await expect(page.getByRole("region", { name: "Decision" })).toContainText(
    "Ana Pérez chose Lucía Torres"
  )
  await waitForEmail(mario, /About your application/)
  await waitForEmail(ines, /About your application/)

  await page.goto(`/analytics?job=${jobId}&days=30`)
  // The hire shows in the figures, from the events the worker projected.
  await expect(async () => {
    await page.reload()
    await expect(
      page
        .locator("dl > div")
        .filter({ has: page.locator("dt", { hasText: /^Hires$/ }) })
    ).toContainText(/Hires\s*1\s*In the last/, { timeout: 2_000 })
  }).toPass({ timeout: 60_000 })
  await expectNoAccessibilityViolations(page)

  expect(purgeDue(mario)).toBe("1")
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByRole("link", { name: "Mario Ruiz" })).toHaveCount(0)
  await expect(page.getByRole("region", { name: /^Hired/ })).toContainText(
    "Lucía Torres"
  )
  await context.close()
  await recorder.close()
})
