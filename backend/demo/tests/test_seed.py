import pytest
from django.utils import timezone

from accounts.models import User
from accounts.sessions import user_memberships
from candidates.models import Application, ConsentRecord
from demo.seed import APPLICANTS, COMPANIES, OWNER_EMAIL, seed
from jobs.models import Job
from tenancy.context import tenant_context

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("test_bucket")]


def test_seed_creates_the_demo_and_can_run_again():
    seed(password="demo-password-123")
    seed(password="demo-password-123")

    owner = User.objects.get(email=OWNER_EMAIL)
    assert owner.check_password("demo-password-123")
    memberships = user_memberships(owner.id)
    assert sorted(m.company_name for m in memberships) == sorted(c.name for c in COMPANIES)
    for membership, demo in zip(
        sorted(memberships, key=lambda m: m.company_name),
        sorted(COMPANIES, key=lambda c: c.name),
        strict=True,
    ):
        with tenant_context(membership.company_id):
            titles = sorted(Job.objects.values_list("title", flat=True))
            assert titles == sorted(job.title for job in demo.jobs)
            statuses = dict(Job.objects.values_list("title", "status"))
            assert all(statuses[job.title] == job.status for job in demo.jobs)
            # Fictional applicants, each with a consent record: the base ones with a
            # stored résumé, and (at Acme) the whole journey and its history too.
            expected = sum(len(APPLICANTS.get(job.title, ())) for job in demo.jobs)
            count = Application.objects.count()
            assert count >= expected
            assert ConsentRecord.objects.count() == count


def test_seed_keeps_what_visitors_changed():
    seed(password="demo-password-123")
    owner = User.objects.get(email=OWNER_EMAIL)
    acme = next(m for m in user_memberships(owner.id) if m.company_name == "Acme Industrial")
    with tenant_context(acme.company_id):
        Job.objects.filter(title="Analista de datos").update(department="Finanzas")

    seed(password="demo-password-123")

    with tenant_context(acme.company_id):
        assert Job.objects.get(title="Analista de datos").department == "Finanzas"


def _acme():
    owner = User.objects.get(email=OWNER_EMAIL)
    return next(m for m in user_memberships(owner.id) if m.company_name == "Acme Industrial")


def test_seed_tells_the_whole_hiring_journey(django_capture_on_commit_callbacks):
    from analytics import projection
    from analytics.models import ApplicationFact
    from answers.models import Answer, Clip
    from events.dispatch import dispatch_all
    from interviews.models import Interview
    from privacy.models import DataRequest
    from scorecards import calibration
    from scorecards.models import Scorecard
    from shortlists.models import Shortlist

    seed(password="demo-password-123")
    seed(password="demo-password-123")  # once is enough: nothing doubles
    acme = _acme()
    with tenant_context(acme.company_id):
        job = Job.objects.get(title="Senior Backend Engineer")
        assert Interview.objects.filter(application__job=job).count() == 8
        assert Scorecard.objects.filter(status="submitted").count() == 18
        # Diego scores a point below the rest of the panel.
        people = calibration.interviewers(Scorecard.objects.all())
        diego = next(p for p in people if p.name == "Diego Ramírez")
        assert diego.enough
        assert diego.deviation().mean == -1.0
        shortlist = Shortlist.objects.get(job=job)
        assert shortlist.finalists.count() == 3
        assert shortlist.shared_at is not None
        assert Answer.objects.exclude(storage_key="").count() == 2
        assert Clip.objects.count() == 1
        [request] = DataRequest.objects.all()
        assert request.status == "received"
        assert request.due_on is not None
        # Six months of history, dated, for analytics: projected from its events.
        with django_capture_on_commit_callbacks(execute=False):
            dispatch_all()
        months = {
            fact.submitted_at.strftime("%Y-%m")
            for fact in ApplicationFact.objects.filter(job__title="Líder de Customer Success")
        }
        assert len(months) >= 6
        assert ApplicationFact.objects.filter(hired_at__isnull=False).count() == 1
        assert projection.rebuild() > 100


def test_no_demo_data_looks_like_a_real_person_or_organization():
    from candidates.models import Candidate

    seed(password="demo-password-123")
    for user in User.objects.all():
        assert user.email.endswith(".example"), user.email
    owner = User.objects.get(email=OWNER_EMAIL)
    for membership in user_memberships(owner.id):
        with tenant_context(membership.company_id):
            for candidate in Candidate.objects.all():
                assert candidate.email.endswith("@example.com"), candidate.email


def test_the_journey_happened_in_the_past():
    from candidates.models import Application as AnyApplication

    seed(password="demo-password-123")
    with tenant_context(_acme().company_id):
        assert not AnyApplication.objects.filter(stage_entered_at__gt=timezone.now()).exists()
        assert not AnyApplication.objects.filter(created_at__gt=timezone.now()).exists()
