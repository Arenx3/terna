/**
 * Reaching into the running stack for what a browser can't do, like letting time
 * pass. Only for tests: it runs Django's shell in the backend container.
 */
import { execFileSync } from "node:child_process"
import { fileURLToPath } from "node:url"

const ROOT = fileURLToPath(new URL("../..", import.meta.url))

function shell(code: string) {
  return execFileSync(
    "docker",
    [
      "compose",
      "exec",
      "-T",
      "backend",
      "python",
      "manage.py",
      "shell",
      "--no-imports",
      "-c",
      code,
    ],
    { cwd: ROOT, encoding: "utf8", timeout: 60_000 }
  )
}

/** The candidate's interviews happened two hours ago, as booked. */
export function interviewsHappened(candidateEmail: string) {
  const email = JSON.stringify(candidateEmail)
  return shell(`
from datetime import timedelta
from django.utils import timezone
from interviews.models import Interview, PanelSeat
from tenancy.context import all_company_ids, tenant_context
moved = 0
for company in all_company_ids():
    with tenant_context(company):
        for interview in Interview.objects.filter(application__candidate__email=${email}, status="scheduled"):
            start = timezone.now() - timedelta(hours=2)
            end = start + timedelta(minutes=interview.duration_minutes)
            PanelSeat.objects.filter(interview=interview).update(starts_at=start, ends_at=end)
            Interview.objects.filter(pk=interview.pk).update(starts_at=start, ends_at=end)
            moved += 1
print(moved)
`)
    .trim()
    .split(/\r?\n/)
    .at(-1)
}
