"""The terna: who the recruiter puts forward, the link the hiring manager opens, and
the decision, which closes the job's process for everyone else, explicitly.

Deciding is one transaction: the chosen person is hired, everyone else still in
the process is moved out with a reason, and each of them either gets the closing
email (queued, at the time chosen) or is marked as closed without one. Nobody is
left out silently: the caller must name every one of them.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.core import signing
from django.db import transaction
from django.utils import timezone

from answers.models import Clip
from candidates import pipeline
from candidates.models import Application
from events.models import EventType
from events.outbox import emit
from jobs.models import Job, PipelineStage, StageKind
from messaging import sending, templates
from messaging.models import TemplateKind
from shortlists.models import MAX_FINALISTS, Finalist, Shortlist

SALT = "shortlists.share"
DAYS = (1, 7, 30)
CLOSED_KINDS = (StageKind.HIRED, StageKind.REJECTED)
MAX_CLIPS = 3


class ShortlistError(ValueError):
    """Something the terna can't be; `code` says why, `detail` what to fix."""

    def __init__(self, code: str, detail: dict | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail or {}


def token(shortlist: Shortlist) -> str:
    return signing.dumps({"c": str(shortlist.company_id), "k": str(shortlist.id)}, salt=SALT)


def read(value: str) -> tuple[str, str] | None:
    """The company and terna a link names, if it's one Terna signed."""
    try:
        data = signing.loads(value, salt=SALT)
        return str(data["c"]), str(data["k"])
    except (signing.BadSignature, KeyError, TypeError):
        return None


def path(shortlist: Shortlist) -> str:
    return f"/terna/{token(shortlist)}"


def link_expired(shortlist: Shortlist) -> bool:
    return shortlist.expires_at is None or shortlist.expires_at <= timezone.now()


def active(job: Job):
    """The job's applications still in the process: not hired, not out of it."""
    return Application.objects.filter(job=job).exclude(stage__kind__in=CLOSED_KINDS)


def of(job: Job) -> Shortlist:
    """The job's terna; an empty, open one until someone puts finalists in it."""
    return Shortlist.objects.filter(job=job).first() or Shortlist(job=job)


def _check_open(shortlist: Shortlist) -> None:
    if shortlist.status == Shortlist.Status.DECIDED:
        raise ShortlistError("shortlist_decided")


def set_finalists(job: Job, items: list[dict]) -> Shortlist:
    """Replace the finalists, in order: [{application, note, clips}]. Each one must
    still be in the process, and each clip one of theirs."""
    _check_open(of(job))
    if len(items) > MAX_FINALISTS:
        raise ShortlistError("too_many_finalists")
    ids = [item["application"] for item in items]
    if len(set(ids)) != len(ids):
        raise ShortlistError("duplicate_finalist")
    candidates = {a.id: a for a in active(job).filter(pk__in=ids)}
    if missing := [pk for pk in ids if pk not in candidates]:
        raise ShortlistError("not_in_process", {"applications": missing})
    for item in items:
        clips = item.get("clips", [])
        if len(clips) > MAX_CLIPS or len(set(clips)) != len(clips):
            raise ShortlistError("clip_choice")
        theirs = Clip.objects.filter(
            pk__in=clips, answer__request__application_id=item["application"]
        ).count()
        if theirs != len(clips):
            raise ShortlistError("clip_choice", {"application": item["application"]})

    with transaction.atomic():
        shortlist, _ = Shortlist.objects.select_for_update().get_or_create(job=job)
        _check_open(shortlist)
        shortlist.finalists.all().delete()
        Finalist.objects.bulk_create(
            [
                Finalist(
                    company_id=shortlist.company_id,
                    shortlist=shortlist,
                    application_id=item["application"],
                    position=position,
                    note=item.get("note", ""),
                    clips=list(item.get("clips", [])),
                )
                for position, item in enumerate(items)
            ]
        )
        shortlist.save(update_fields=["updated_at"])
    return shortlist


def share(shortlist: Shortlist, days: int, user) -> Shortlist:
    """Open the link for `days` from now. Sharing again moves the expiry."""
    if days not in DAYS:
        raise ShortlistError("share_expiry")
    _check_open(shortlist)
    if not shortlist.pk or not shortlist.finalists.exists():
        raise ShortlistError("no_finalists")
    with transaction.atomic():
        shortlist.shared_at = timezone.now()
        shortlist.shared_by_name = user.full_name
        shortlist.expires_at = shortlist.shared_at + timedelta(days=days)
        shortlist.save(update_fields=["shared_at", "shared_by_name", "expires_at", "updated_at"])
        job = shortlist.job
        finalists = list(shortlist.finalists.values_list("application_id", flat=True))
        emit(
            EventType.SHORTLIST_SHARED,
            entity_type="job",
            entity_id=job.id,
            label=job.title,
            payload={
                "job_id": str(job.id),
                "finalists": finalists,
                "expires_at": shortlist.expires_at,
                # Who the notification is for: the job's hiring manager.
                "notify": [str(job.hiring_manager_id)] if job.hiring_manager_id else [],
                "application_id": finalists[0],
            },
        )
    return shortlist


@dataclass
class Closing:
    """The email for those not chosen, per language, still with the candidate's
    variables in it; each person gets it filled in with their own."""

    texts: dict[str, templates.Text]
    scheduled_for: datetime | None = None


def closing_drafts(job: Job, applications: list[Application]) -> dict[str, templates.Text]:
    """The company's closing email in each language these people speak, ready to edit."""
    drafts: dict[str, templates.Text] = {}
    for application in applications:
        language = sending.language_of(application)
        if language not in drafts:
            drafts[language] = sending.draft(
                application, TemplateKind.REJECTION, language, hide_candidate=True
            )
    return drafts


def _stage(job: Job, kind: str) -> PipelineStage:
    return PipelineStage.objects.filter(job=job, kind=kind).order_by("position").first()


def decide(
    shortlist: Shortlist,
    *,
    chosen_id: int,
    reason: str,
    send: list[int],
    skip: list[int],
    closing: Closing,
    user,
) -> Shortlist:
    """The hiring manager's choice, and the close for everyone else in the process."""
    with transaction.atomic():
        shortlist = Shortlist.objects.select_for_update().select_related("job").get(pk=shortlist.pk)
        _check_open(shortlist)
        job = shortlist.job
        finalists = set(shortlist.finalists.values_list("application_id", flat=True))
        if chosen_id not in finalists:
            raise ShortlistError("not_a_finalist")
        if not reason.strip():
            raise ShortlistError("reason_required")

        others = {
            a.id: a
            for a in active(job)
            .select_for_update(of=("self",))
            .select_related("candidate", "job", "stage")
            .exclude(pk=chosen_id)
        }
        named = set(send) | set(skip)
        if set(send) & set(skip):
            raise ShortlistError("closure_both", {"applications": sorted(set(send) & set(skip))})
        if missing := sorted(set(others) - named):
            raise ShortlistError("closure_incomplete", {"applications": missing})
        if unknown := sorted(named - set(others)):
            raise ShortlistError("not_in_process", {"applications": unknown})

        texts = {}
        for pk in send:
            language = sending.language_of(others[pk])
            text = closing.texts.get(language)
            if text is None:
                raise ShortlistError("closing_missing", {"language": language})
            values = sending.values_for(others[pk])
            subject = templates.render(text.subject, values)
            body = templates.render(text.body, values)
            if templates.unrendered(subject) or templates.unrendered(body):
                raise ShortlistError("unrendered_variable", {"language": language})
            texts[pk] = (subject, body, language)

        # A finalist who withdrew or was moved out since can't be the one hired.
        chosen = active(job).filter(pk=chosen_id).first()
        if chosen is None:
            raise ShortlistError("not_in_process", {"applications": [chosen_id]})
        hired, rejected = _stage(job, StageKind.HIRED), _stage(job, StageKind.REJECTED)
        pipeline.move(chosen.id, hired, expected_stage_id=chosen.stage_id)
        for pk, application in others.items():
            pipeline.move(
                pk,
                rejected,
                expected_stage_id=application.stage_id,
                reason=Application.RejectionReason.OTHER_CANDIDATE,
            )
        for pk, (subject, body, language) in texts.items():
            sending.queue(
                others[pk],
                kind=TemplateKind.REJECTION,
                subject=subject,
                body=body,
                language=language,
                scheduled_for=closing.scheduled_for,
            )

        shortlist.status = Shortlist.Status.DECIDED
        shortlist.chosen_id = chosen_id
        shortlist.reason = reason.strip()
        shortlist.decided_at = timezone.now()
        shortlist.decided_by = user
        shortlist.decided_by_name = user.full_name
        shortlist.closure = {"sent": sorted(send), "skipped": sorted(skip)}
        shortlist.save()
        emit(
            EventType.SHORTLIST_DECIDED,
            entity_type="job",
            entity_id=job.id,
            label=job.title,
            payload={
                "job_id": str(job.id),
                "chosen": chosen_id,
                "finalists": sorted(finalists),
                "sent": len(send),
                "skipped": len(skip),
                "scheduled_for": closing.scheduled_for,
            },
        )
    return shortlist
