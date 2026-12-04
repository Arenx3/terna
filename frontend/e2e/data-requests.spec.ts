import { expect, test, type Page } from "@playwright/test"

import {
  applyAs,
  careersPathOf,
  createJob,
  expectNoAccessibilityViolations,
  newAdmin,
} from "./helpers.ts"
import { uniqueEmail, waitForEmail } from "./mailpit.ts"

function linkTo(text: string, path: string): string {
  const match = text.match(new RegExp(`https?://\\S+(${path}\\S+)`))
  if (!match) throw new Error(`No ${path} link in:\n${text}`)
  return match[1]
}

/** From the portal: ask, then confirm from the email. Returns the reference. */
async function ask(candidate: Page, email: string, kind: string) {
  const section = candidate.getByRole("region", { name: "Your personal data" })
  await section.getByRole("radio", { name: new RegExp(`^${kind}`) }).check()
  await section.getByRole("button", { name: "Send request" }).click()
  const sent = section.getByRole("status")
  await expect(sent).toContainText("We sent you an email to confirm request")
  const reference =
    ((await sent.textContent()) ?? "").match(/SOL-\d+/)?.[0] ?? ""
  const confirmation = await waitForEmail(
    email,
    new RegExp(`Confirm your request ${reference}`)
  )
  await candidate.goto(linkTo(confirmation.text, "/data-requests/"))
  await expect(
    candidate.getByRole("heading", { name: "Confirm your request" })
  ).toBeVisible()
  await expectNoAccessibilityViolations(candidate)
  await candidate.getByRole("button", { name: "Confirm request" }).click()
  await expect(
    candidate.getByRole("heading", {
      name: `We received your request ${reference}`,
    })
  ).toBeVisible()
  return reference
}

test("a person asks for their data and then for its erasure, answered on time", async ({
  page,
  browser,
}) => {
  test.setTimeout(240_000)
  await newAdmin(page, uniqueEmail("arco"), "ARCO E2E", "Ana Pérez")
  const jobId = await createJob(page, "Treasury Analyst", true)
  const careersPath = await careersPathOf(page)
  const email = uniqueEmail("lucia")
  await applyAs(browser, `${careersPath}/jobs/${jobId}`, {
    name: "Lucía Torres",
    email,
  })
  const received = await waitForEmail(email, /application/)
  const portal = linkTo(received.text, "/portal/")
  const context = await browser.newContext({ locale: "en-US" })
  const candidate = await context.newPage()
  await candidate.goto(portal)
  await expect(
    candidate.getByRole("region", { name: "Your personal data" })
  ).toBeVisible()
  await expectNoAccessibilityViolations(candidate)

  // Access: the admins see it with its deadlines, and answer with an export.
  const access = await ask(candidate, email, "Access")
  await page.goto("/settings/privacy")
  const inbox = page.getByRole("region", {
    name: /Data requests \(ARCO \/ GDPR\)/,
  })
  await expect(inbox.getByText(access)).toBeVisible()
  await expect(inbox.getByText(/Due .*days? left/).first()).toBeVisible()
  await expectNoAccessibilityViolations(page)
  await inbox.getByRole("button", { name: "Answer" }).click()
  const dialog = page.getByRole("dialog", { name: `Access · ${access}` })
  await expect(dialog.getByText("LFPDPPP deadline")).toBeVisible()
  await expect(dialog.getByText("GDPR deadline")).toBeVisible()
  await dialog
    .getByRole("button", { name: "Prepare the export and answer" })
    .click()
  await expect(
    dialog.getByRole("link", { name: "Download the export" })
  ).toBeVisible({ timeout: 60_000 })
  await page.keyboard.press("Escape")

  // The person gets the link by email; it downloads their data.
  const ready = await waitForEmail(email, /Your data is ready/)
  const download = await candidate.request.get(
    linkTo(ready.text, "/api/data-requests/export/")
  )
  expect(download.status()).toBe(200)
  expect(download.headers()["content-type"]).toContain("zip")

  // Erasure: confirmed, then the admins erase everything of hers.
  await candidate.goto(portal)
  const erasure = await ask(candidate, email, "Erasure")
  await page.reload()
  await inbox
    .getByRole("listitem")
    .filter({ hasText: erasure })
    .getByRole("button", { name: "Answer" })
    .click()
  const erase = page.getByRole("dialog", { name: `Erasure · ${erasure}` })
  await erase.getByRole("button", { name: "Erase all their data" }).click()
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Erase their data" })
    .click()
  await expect(erase.getByText("Data erased").first()).toBeVisible({
    timeout: 60_000,
  })
  await page.keyboard.press("Escape")
  await waitForEmail(email, new RegExp(`We answered your request ${erasure}`))

  // Nowhere to be found: not on the board, and her portal link leads nowhere.
  await page.goto(`/jobs/${jobId}/candidates`)
  await expect(page.getByRole("link", { name: "Lucía Torres" })).toHaveCount(0)
  await candidate.goto(portal)
  await expect(
    candidate.getByRole("region", { name: "Your personal data" })
  ).toHaveCount(0)
  await context.close()
})
