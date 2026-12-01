import { expect, test, type Page } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

const JOB = "Site Reliability Engineer"

/** Path of the portal link in an email, ready for page.goto(). */
function portalLink(text: string): string {
  const match = text.match(/https?:\/\/\S+(\/portal\/\S+)/)
  if (!match) throw new Error(`No portal link in:\n${text}`)
  return match[1]
}

async function moveWithKeyboard(page: Page, name: string, stage: string) {
  await page.getByRole("button", { name: `Actions for ${name}` }).focus()
  await page.keyboard.press("Enter")
  const item = page.getByRole("menuitem", { name: stage, exact: true })
  await expect(item).toBeVisible()
  await item.focus()
  await page.keyboard.press("Enter")
}

test("a candidate follows their application from the portal, and withdraws", async ({
  page,
  browser,
}) => {
  test.setTimeout(120_000)
  await newAdmin(page, uniqueEmail("portal"), "Portal E2E", "Ana Pérez")
  const jobId = await createJob(page, JOB, true)
  const careersPath = await careersPathOf(page)
  const email = uniqueEmail("lucia")
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email,
  })

  // The confirmation brings her own link: no account, no password.
  const confirmation = await waitForEmail(email, /application/)
  const link = portalLink(confirmation.text)
  const context = await browser.newContext({ locale: "en-US" })
  const candidate = await context.newPage()
  await candidate.goto(link)
  await expect(
    candidate.getByRole("heading", { level: 1, name: "Hi, Lucía" })
  ).toBeVisible()
  const card = candidate.getByRole("article", { name: JOB })
  await expect(
    card.locator("[aria-current=step]", { hasText: "Received" })
  ).toBeVisible()
  await expectNoAccessibilityViolations(candidate)

  // The team moves her on; her portal follows without a reload.
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByText("Live", { exact: true })).toBeVisible()
  await moveWithKeyboard(page, "Lucía Torres", "Interview")
  await expect(card.getByText("You're in the interview stage")).toBeVisible({
    timeout: 25_000,
  })
  await expect(
    card.locator("[aria-current=step]", { hasText: "Interviews" })
  ).toBeVisible()

  // She steps out; the board hears it at once, and the log keeps it.
  await card.getByRole("button", { name: "Withdraw application" }).click()
  const confirm = candidate.getByRole("alertdialog", {
    name: `Withdraw your application for ${JOB}?`,
  })
  await expect(confirm).toBeVisible()
  // Measured once it has faded in, not halfway.
  await confirm.evaluate((dialog) =>
    Promise.all(dialog.getAnimations().map((animation) => animation.finished))
  )
  await expectNoAccessibilityViolations(candidate)
  await confirm.getByRole("button", { name: "Withdraw application" }).click()
  await expect(card.getByText(/^You withdrew this application/)).toBeVisible()
  await expect(
    card.getByRole("button", { name: "Withdraw application" })
  ).toHaveCount(0)
  await expect(page.getByRole("region", { name: /^Rejected/ })).toContainText(
    "Withdrew",
    { timeout: 5_000 }
  )
  await page.goto("/settings/audit")
  await expect(
    page.getByRole("listitem").filter({
      hasText: `Lucía Torres withdrew their application for ${JOB}`,
    })
  ).toBeVisible({ timeout: 10_000 })

  // A link that isn't hers, or isn't whole, opens nothing.
  await candidate.goto(`${link.slice(0, -4)}xxxx`)
  await expect(
    candidate.getByRole("heading", { name: "We couldn't find this link" })
  ).toBeVisible()

  // Lost the email? The careers page sends the link again.
  await candidate.goto(careersPath)
  await candidate.getByLabel("Email").fill(email.toUpperCase())
  await candidate.getByRole("button", { name: "Send me the link" }).click()
  await expect(candidate.getByRole("status")).toContainText(
    "your link is on its way"
  )
  const again = await waitForEmail(email, /Your link to follow/)
  await candidate.goto(portalLink(again.text))
  await expect(card.getByText(/^You withdrew this application/)).toBeVisible()
  await context.close()
})
