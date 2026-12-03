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

/**
 * Six candidates of this job already interviewed by the company's admin and a
 * new colleague, who scored each competency one point lower than the admin.
 */
export function panelHistory(jobId: string, colleagueEmail: string) {
  const job = JSON.stringify(jobId)
  const email = JSON.stringify(colleagueEmail)
  return shell(`
from datetime import timedelta
from django.utils import timezone
from accounts.models import Membership, User
from candidates.models import Application, Candidate
from interviews.models import Interview, PanelSeat
from jobs.models import Job
from scorecards.models import Scorecard
from tenancy.context import all_company_ids, tenant_context
made = 0
for company in all_company_ids():
    with tenant_context(company):
        job = Job.objects.filter(pk=${job}).first()
        if job is None:
            continue
        admin = Membership.objects.filter(role="admin").select_related("user").first().user
        colleague = User.objects.create_user(${email}, None, full_name="Diego Ramírez", email_verified_at=timezone.now())
        Membership.objects.create(company_id=company, user=colleague, role="interviewer")
        start = timezone.now() - timedelta(days=2)
        for index in range(6):
            person = Candidate.objects.create(full_name=f"Persona {index + 1}", email=f"persona{index}-{job.pk}@example.com")
            application = Application.objects.create(job=job, candidate=person, stage=job.stages.order_by("position").first())
            interview = Interview.objects.create(application=application, title="Técnica", duration_minutes=60, mode="video", window_starts_at=start - timedelta(days=1), window_ends_at=start + timedelta(days=1), status="scheduled", starts_at=start, ends_at=start + timedelta(hours=1))
            for user, score in ((admin, 3), (colleague, 2)):
                PanelSeat.objects.create(interview=interview, user=user)
                Scorecard.objects.create(interview=interview, interviewer=user, interviewer_name=user.full_name, status="submitted", recommendation="yes", submitted_at=timezone.now(), ratings=[{"competency": n, "name": name, "score": score, "justification": "Evidencia escrita."} for n, name in enumerate(("Diseño de APIs", "Comunicación"))])
            made += 1
print(made)
`)
    .trim()
    .split(/\r?\n/)
    .at(-1)
}

/**
 * The candidate was turned down thirteen months ago and the admins were told a
 * week ago: the daily purge runs now. Returns how many applications it purged.
 */
export function purgeDue(candidateEmail: string) {
  const email = JSON.stringify(candidateEmail)
  return shell(`
from datetime import timedelta
from dateutil.relativedelta import relativedelta
from django.utils import timezone
from candidates.models import Application
from privacy import retention
from tenancy.context import all_company_ids, tenant_context
purged = 0
for company in all_company_ids():
    with tenant_context(company):
        found = list(Application.objects.filter(candidate__email=${email}))
        if not found:
            continue
        for application in found:
            rejected = application.job.stages.get(kind="rejected")
            Application.objects.filter(pk=application.pk).update(
                stage=rejected,
                rejection_reason="requirements",
                stage_entered_at=timezone.now() - relativedelta(months=13),
                purge_warned_at=timezone.now() - timedelta(days=8),
            )
        purged += retention.purge()
print(purged)
`)
    .trim()
    .split(/\r?\n/)
    .at(-1)
}
