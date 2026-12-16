import {
  expect,
  test,
  type Browser,
  type Page,
  type Route,
} from "@playwright/test"
import { fileURLToPath } from "node:url"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

// Chromium's fake camera and microphone, no prompt: a test pattern, and someone
// speaking Spanish (14 s, looped) for the transcript to follow. In Google Chrome,
// not the bundled Chromium: the team's player needs H.264 and AAC.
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
  await panel.getByRole("tab", { name: "Interviews" }).click()
  await panel.getByRole("button", { name: "Invite to answer" }).click()
  await expect(panel.getByText(/sent the link/)).toBeVisible()

  const email = await waitForEmail(candidateEmail, /questions/i)
  const link = email.text.match(/https?:\/\/[^\s]+(\/answers\/[^\s]+)/)?.[1]
  expect(link).toBeTruthy()
  return { link: link ?? "", name }
}

test.describe("with a camera", () => {
  test("a candidate records a video answer, and the team watches it", async ({
    page,
    browser,
  }) => {
    test.setTimeout(420_000)
    const { link, name } = await invitedCandidate(page, browser, "respond")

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

    // And watches it, once the media worker has made it ready to stream.
    await page.getByRole("link", { name }).click()
    const panel = page.getByRole("dialog", { name })
    await panel.getByRole("tab", { name: "Interviews" }).click()
    const video = panel.getByLabel("Answer to question 1")
    await expect(video).toBeVisible({ timeout: 90_000 })
    await expect(video).toHaveAttribute("poster", /thumbnail\.jpg/)
    await expect(panel.getByText(/^0:1[45]$/)).toBeVisible()
    // The real length, read from the stream, and it plays.
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.duration), {
        timeout: 20_000,
      })
      .toBeGreaterThan(13)
    await video.evaluate((v: HTMLVideoElement) => {
      v.muted = true
      return v.play()
    })
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(1)
    await expect(panel.getByText(/won't play/)).toHaveCount(0)

    // Then what was said, transcribed on the ml worker. (How well, and in which
    // language, is for `evaluate_transcription`: CI runs the smallest model here.)
    const transcript = panel.getByRole("region", { name: "Transcript" })
    await expect(transcript).toBeVisible({ timeout: 120_000 })
    await expectNoAccessibilityViolations(page)
    const time = () => video.evaluate((v: HTMLVideoElement) => v.currentTime)

    // A click on a word plays from the moment it was said, and the transcript
    // follows: the word being heard is highlighted.
    await video.evaluate((v: HTMLVideoElement) => v.pause())
    const word = transcript.locator("span[data-start]").nth(6)
    const said = Number(await word.getAttribute("data-start"))
    await word.click()
    await expect.poll(time).toBeGreaterThanOrEqual(said)
    expect(await time()).toBeLessThan(said + 3)
    await expect(transcript.locator("[aria-current=true]")).toHaveCount(1)

    // By keyboard: K pauses, L goes 5 s ahead, a line's time plays from it.
    await page.keyboard.press("k")
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.paused))
      .toBe(true)
    const paused = await time()
    await page.keyboard.press("l")
    await expect.poll(time).toBeGreaterThan(Math.min(paused + 4.5, 13))
    const line = transcript.getByRole("button", { name: /^Play from / }).first()
    const start = Number(await line.getAttribute("data-start"))
    await line.focus()
    await page.keyboard.press("Enter")
    await expect.poll(time).toBeGreaterThanOrEqual(start)
    expect(await time()).toBeLessThan(start + 3)

    // The reviewer's speed. And the player offers no download.
    await panel.getByRole("button", { name: "1.5×" }).click()
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.playbackRate))
      .toBe(1.5)
    await expect(video).toHaveAttribute("controlslist", /nodownload/)

    // Later, the team searches what every candidate said. Some of her longest
    // words (whatever the model heard) find her answer at the second they were
    // said, and open it there.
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
    const jobId = new URL(page.url()).pathname.split("/")[2]
    await page.goto(`/jobs/${jobId}/answers`)
    await page
      .getByRole("searchbox", { name: "Search what candidates said" })
      .fill(longest.join(" or "))
    const moment = page.locator("main a[href*='at=']").first()
    await expect(moment).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole("heading", { level: 2, name })).toBeVisible()
    await expectNoAccessibilityViolations(page)
    const at = Number(
      new URL(
        (await moment.getAttribute("href")) ?? "",
        page.url()
      ).searchParams.get("at")
    )
    await moment.click()
    const opened = page.getByRole("dialog", { name })
    const playing = opened.getByLabel("Answer to question 1")
    await expect
      .poll(() => playing.evaluate((v: HTMLVideoElement) => v.currentTime), {
        timeout: 20_000,
      })
      .toBeGreaterThanOrEqual(at - 0.5)

    // A stretch of it, shared as a clip: selected in the transcript, linked for a day.
    await playing.evaluate((v: HTMLVideoElement) => v.pause())
    await opened.locator("span[data-from]").nth(3).waitFor()
    await page.evaluate(() => {
      const words = document.querySelectorAll("[role=dialog] span[data-from]")
      const range = document.createRange()
      range.setStartBefore(words[1])
      range.setEndAfter(words[3])
      document.getSelection()?.removeAllRanges()
      document.getSelection()?.addRange(range)
    })
    const share = opened.getByRole("group", { name: "Share a clip" })
    await expect(share.getByText(/^Selected /)).toBeVisible()
    await share.getByRole("button", { name: "1 day" }).click()
    await share.getByRole("button", { name: "Create link" }).click()
    const clip = await share
      .getByRole("textbox", { name: "Clip link" })
      .inputValue()
    expect(clip).toContain("/clips/")

    // Whoever opens it sees that stretch, and who said it; the audit log, both.
    await page.goto(clip)
    await expect(
      page.getByRole("heading", { level: 1, name: QUESTION })
    ).toBeVisible()
    await expect(page.getByText(name, { exact: true })).toBeVisible()
    await expect(page.getByLabel(QUESTION)).toBeVisible()
    await expectNoAccessibilityViolations(page)
    await page.goto("/settings/audit?area=clip")
    await expect(
      page.getByText(`shared a clip of ${name}'s answer`)
    ).toBeVisible({ timeout: 15_000 })
    await expect(
      page.getByText(`watched a clip of ${name}'s answer`)
    ).toBeVisible()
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

/** Swap the take kept in the browser for an 11 MB WebM: three parts to upload. */
async function enlargePendingTake(page: Page) {
  await page.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open("terna", 1)
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
    })
    // EBML, then the DocType "webm": what storage checks the file starts with.
    const header = new Uint8Array([
      0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81, 0x01, 0x42, 0x82, 0x84,
      0x77, 0x65, 0x62, 0x6d,
    ])
    const blob = new Blob([header, new Uint8Array(11 * 1024 * 1024)], {
      type: "video/webm",
    })
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction("pending-takes", "readwrite")
      const cursor = transaction.objectStore("pending-takes").openCursor()
      cursor.onsuccess = () => {
        if (!cursor.result) return
        cursor.result.update({ ...cursor.result.value, blob })
        cursor.result.continue()
      }
      transaction.oncomplete = () => resolve()
      transaction.onerror = () => reject(transaction.error)
    })
    db.close()
  })
}

const pendingTakeCount = (page: Page) =>
  page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const request = indexedDB.open("terna", 1)
        request.onsuccess = () => {
          const count = request.result
            .transaction("pending-takes")
            .objectStore("pending-takes")
            .count()
          count.onsuccess = () => resolve(count.result)
        }
      })
  )

test.describe("on a bad connection", () => {
  test("a take survives a reload, and a cut upload resumes where it stopped", async ({
    page,
    browser,
  }) => {
    test.setTimeout(180_000)
    const { link } = await invitedCandidate(page, browser, "respond-resume")
    const context = await browser.newContext({
      permissions: ["camera", "microphone"],
    })
    const candidate = await context.newPage()

    // Every part PUT to storage, by number; part 2 is where things go wrong.
    const sent = new Map<number, number>()
    const finished = new Set<number>()
    let onPart2: ((route: Route) => Promise<void>) | null = null
    await candidate.route(/[?&]partNumber=\d+/, async (route) => {
      if (route.request().method() !== "PUT") return route.continue()
      const part = Number(
        new URL(route.request().url()).searchParams.get("partNumber")
      )
      sent.set(part, (sent.get(part) ?? 0) + 1)
      if (part === 2 && onPart2) {
        const trouble = onPart2
        onPart2 = null
        return trouble(route)
      }
      const response = await route.fetch()
      await route.fulfill({ response })
      finished.add(part)
    })
    const partsOneAndThree = () =>
      expect.poll(() => finished.has(1) && finished.has(3)).toBe(true)

    await candidate.goto(link)
    await candidate.getByRole("button", { name: "Start" }).click()
    await candidate
      .getByRole("group", { name: "How do you want to answer?" })
      .getByText("Video")
      .click()
    await candidate.getByRole("button", { name: "Prepare and record" }).click()
    // The countdown starts it.
    await expect(candidate.getByRole("button", { name: "Stop" })).toBeVisible()
    await candidate.waitForTimeout(1_500)
    await candidate.getByRole("button", { name: "Stop" }).click()
    await expect(
      candidate.getByRole("button", { name: "Use this recording" })
    ).toBeVisible()

    // The page goes away before the take is saved: it's still there, take spent.
    await candidate.reload()
    await expect(
      candidate.getByRole("heading", { name: QUESTION })
    ).toBeVisible()
    await expect(
      candidate.getByText(/We kept the recording you made before/)
    ).toBeVisible()
    await expect(
      candidate.getByRole("button", { name: "Record again (1 left)" })
    ).toBeVisible()

    // A longer take, three parts. The connection drops while part 2 goes.
    await enlargePendingTake(candidate)
    await candidate.reload()
    onPart2 = async (route) => {
      await partsOneAndThree()
      await context.setOffline(true)
      await route.abort("internetdisconnected")
    }
    await candidate.getByRole("button", { name: "Use this recording" }).click()
    await expect(candidate.getByText(/No connection/)).toBeVisible()
    await context.setOffline(false)
    await expect(candidate.getByText(/Recording saved/)).toBeVisible({
      timeout: 30_000,
    })
    // Back online, only what was missing went again.
    expect(Object.fromEntries(sent)).toEqual({ 1: 1, 2: 2, 3: 1 })
    expect(await pendingTakeCount(candidate)).toBe(0)

    // The last take: the page reloads halfway through its upload, and goes on.
    sent.clear()
    finished.clear()
    await candidate
      .getByRole("button", { name: "Record again (1 take left)" })
      .click()
    await candidate.getByRole("button", { name: "Prepare and record" }).click()
    // The countdown starts it.
    await expect(candidate.getByRole("button", { name: "Stop" })).toBeVisible()
    await candidate.waitForTimeout(1_500)
    await candidate.getByRole("button", { name: "Stop" }).click()
    await expect(
      candidate.getByRole("button", { name: "Use this recording" })
    ).toBeVisible()
    await enlargePendingTake(candidate)
    await candidate.reload()
    let held: Route | null = null
    onPart2 = async (route) => {
      held = route
    }
    await candidate.getByRole("button", { name: "Use this recording" }).click()
    await partsOneAndThree()
    await expect.poll(() => held !== null).toBe(true)
    await candidate.reload()
    await (held as Route | null)?.abort().catch(() => undefined)
    await expect(candidate.getByText(/Recording saved/)).toBeVisible({
      timeout: 30_000,
    })
    expect(Object.fromEntries(sent)).toEqual({ 1: 1, 2: 2, 3: 1 })
    await candidate.close()
  })
})
