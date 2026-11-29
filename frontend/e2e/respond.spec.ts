import { expect, test, type Browser, type Page } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

// Chromium's fake camera and microphone: a test pattern and a beep, no prompt.
test.use({
  launchOptions: {
    args: [
      "--use-fake-ui-for-media-stream",
      "--use-fake-device-for-media-stream",
    ],
  },
})

const QUESTION = "Tell us about a pipeline you're proud of."

/** A job with one question (text, audio or video), and a candidate invited to it. */
async function invitedCandidate(
  page: Page,
  browser: Browser,
  label: string
): Promise<{ link: string; name: string }> {
  await newAdmin(page, uniqueEmail(label), `${label} E2E`, "Ana Pérez")
  const jobId = await createJob(page, "Data Engineer", true)

  await page.goto(`/jobs/${jobId}`)
  await page.getByRole("button", { name: "Add question" }).click()
  await page.getByRole("textbox", { name: "Question 1" }).fill(QUESTION)
  await page.getByLabel("Prep (s)").fill("3")
  await page.getByLabel("Max (s)").fill("15")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved.")).toBeVisible()

  const name = "Lucía Torres"
  const candidateEmail = uniqueEmail(`${label}-lucia`)
  await applyAs(browser, `${await careersPathOf(page)}/jobs/${jobId}`, {
    name,
    email: candidateEmail,
  })
  await page.goto(`/jobs/${jobId}/candidates`)
  await page.getByRole("link", { name }).click()
  const panel = page.getByRole("dialog", { name })
  await panel.getByRole("tab", { name: "Answers" }).click()
  await panel.getByRole("button", { name: "Invite to answer" }).click()
  await expect(panel.getByText(/sent the link/)).toBeVisible()

  const email = await waitForEmail(candidateEmail, /questions/i)
  const link = email.text.match(/https?:\/\/[^\s]+(\/answers\/[^\s]+)/)?.[1]
  expect(link).toBeTruthy()
  return { link: link ?? "", name }
}

test.describe("with a camera", () => {
  test("a candidate records a video answer and sends their answers", async ({
    page,
    browser,
  }) => {
    test.setTimeout(180_000)
    const { link } = await invitedCandidate(page, browser, "respond")

    // The candidate, from the email, in a browser of their own.
    const context = await browser.newContext({
      permissions: ["camera", "microphone"],
    })
    const candidate = await context.newPage()
    await candidate.goto(link)
    await expect(
      candidate.getByRole("heading", { name: "Hi, Lucía" })
    ).toBeVisible()
    await expectNoAccessibilityViolations(candidate)
    await candidate.getByRole("button", { name: "Start" }).click()

    await expect(
      candidate.getByRole("heading", { name: QUESTION })
    ).toBeVisible()
    await candidate
      .getByRole("group", { name: "How do you want to answer?" })
      .getByText("Video")
      .click()
    await expect(candidate.getByText("2 takes left")).toBeVisible()
    await candidate.getByRole("button", { name: "Prepare and record" }).click()
    // The timer is read out, not only shown.
    const announced = (text: RegExp) =>
      expect(
        candidate.getByRole("status").filter({ hasText: text })
      ).toBeAttached()
    await announced(/recording starts in 3 seconds/)
    await candidate.getByRole("button", { name: "Start now" }).click()
    await announced(/Recording\. You have up to/)
    await candidate.waitForTimeout(2_000)
    await candidate.getByRole("button", { name: "Stop" }).click()
    await announced(/Recording finished/)

    // The take counted when it started. The second one runs on its own: the
    // countdown starts it, the clock moves, and it stops at the limit.
    await candidate
      .getByRole("button", { name: "Record again (1 left)" })
      .click()
    await expect(candidate.getByText("1 take left")).toBeVisible()
    await candidate.getByRole("button", { name: "Prepare and record" }).click()
    await expect(candidate.getByRole("button", { name: "Stop" })).toBeVisible()
    await expect(candidate.getByText(/0:0[2-9] \/ 0:15/)).toBeVisible()
    await expect(
      candidate.getByRole("button", { name: "Use this recording" })
    ).toBeVisible({ timeout: 25_000 })
    await expect(
      candidate.getByRole("button", { name: /Record again/ })
    ).toHaveCount(0)
    await candidate.getByRole("button", { name: "Use this recording" }).click()
    await expect(
      candidate.getByText(/Recording saved \(0:1[45]\)/)
    ).toBeVisible({ timeout: 30_000 })

    await candidate.getByRole("button", { name: "Review and send" }).click()
    await candidate.getByRole("button", { name: "Send answers" }).click()
    await expect(
      candidate.getByRole("heading", { name: "Your answers were sent" })
    ).toBeVisible()
    // Chromium's fake devices can keep a context from closing: the page goes, the
    // context with it at the end of the run.
    await candidate.close()

    // The team sees it on the board.
    await page.keyboard.press("Escape")
    await expect(page.getByText("Answered")).toBeVisible({ timeout: 15_000 })
  })
})

test.describe("without a camera", () => {
  test("a candidate without the camera answers in writing, by keyboard", async ({
    page,
    browser,
  }) => {
    test.setTimeout(180_000)
    const { link } = await invitedCandidate(page, browser, "respond-keys")

    // The candidate says no when the browser asks for the camera and microphone.
    const context = await browser.newContext()
    await context.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () =>
        Promise.reject(new DOMException("Permission denied", "NotAllowedError"))
    })
    const candidate = await context.newPage()
    await candidate.goto(link)
    await candidate.getByRole("button", { name: "Start" }).press("Enter")
    await expect(
      candidate.getByRole("heading", { name: QUESTION })
    ).toBeFocused()

    // Video: the page says why it can't record, and keeps the other formats.
    await candidate.getByRole("radio", { name: "Text" }).focus()
    await candidate.keyboard.press("ArrowRight")
    await candidate.keyboard.press("ArrowRight")
    await expect(candidate.getByRole("radio", { name: "Video" })).toBeChecked()
    await expect(candidate.getByRole("alert")).toHaveText(
      /didn't allow the camera or microphone.*choose another way to answer/
    )
    await expectNoAccessibilityViolations(candidate)

    // Back to text, and the whole answer from the keyboard.
    await candidate.keyboard.press("ArrowLeft")
    await candidate.keyboard.press("ArrowLeft")
    await expect(candidate.getByRole("radio", { name: "Text" })).toBeChecked()
    await candidate.keyboard.press("Tab")
    const answer = candidate.getByRole("textbox", { name: "Your answer" })
    await expect(answer).toBeFocused()
    await candidate.keyboard.type("I moved our nightly batch to streaming.")
    await expect(candidate.getByText("39 / 1500")).toBeVisible()
    await candidate.keyboard.press("Tab")
    await expect(
      candidate.getByRole("button", { name: "Save answer" })
    ).toBeFocused()
    await candidate.keyboard.press("Enter")
    await expect(candidate.getByText("Saved.")).toBeVisible()

    await candidate
      .getByRole("button", { name: "Review and send" })
      .press("Enter")
    await candidate.getByRole("button", { name: "Send answers" }).press("Enter")
    await expect(
      candidate.getByRole("heading", { name: "Your answers were sent" })
    ).toBeVisible()
    await candidate.close()
  })
})
