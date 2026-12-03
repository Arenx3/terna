"""The terna over the API.

Admins and recruiters build it and share it. The job's hiring manager sees it once
it's shared, while the link lasts (and the decision for good once taken), and
decides; so may an admin or recruiter, on their behalf. Opening a shared link needs
what the job needs: being in that company, as someone who may see that job.
"""

from statistics import mean

from django.conf import settings
from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView, IsCompanyMember, current_membership
from answers import clips as clip_links
from answers.models import Clip, TranscriptSegment
from candidates import blind
from candidates.access import MANAGERS, Role, can_manage
from candidates.models import Application
from jobs.models import Job
from jobs.views import CanSeeJobs, visible_jobs
from messaging import templates
from scorecards import services as scorecards
from scorecards.models import Scorecard
from screening.serializers import ScreeningSerializer
from screening.views import describe_screening
from shortlists import services
from shortlists.models import MAX_FINALISTS, Shortlist
from tenancy.context import current_company_id

# -- What a terna looks like ------------------------------------------------------


class FinalistStageSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    kind = serializers.CharField()
    name = serializers.CharField()


class ScoreWithEvidenceSerializer(serializers.Serializer):
    interviewer_name = serializers.CharField()
    score = serializers.IntegerField()
    justification = serializers.CharField(help_text="The evidence the score rests on.")


class CompetencySummarySerializer(serializers.Serializer):
    name = serializers.CharField()
    n = serializers.IntegerField()
    average = serializers.FloatField(allow_null=True)
    low = serializers.IntegerField(allow_null=True)
    high = serializers.IntegerField(allow_null=True)
    ratings = ScoreWithEvidenceSerializer(many=True, help_text="Every score behind the average.")


class LeaningSerializer(serializers.Serializer):
    interviewer_name = serializers.CharField()
    recommendation = serializers.ChoiceField(choices=Scorecard.Recommendation.choices)
    summary = serializers.CharField(allow_blank=True)


class FinalistScorecardsSerializer(serializers.Serializer):
    owed = serializers.BooleanField(
        help_text="The caller still owes their own scorecard: the others stay hidden."
    )
    sent = serializers.IntegerField()
    recommendations = LeaningSerializer(many=True)
    competencies = CompetencySummarySerializer(many=True)


class ClipSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    path = serializers.CharField(allow_null=True, help_text="Null once the clip expired.")
    question = serializers.CharField()
    start = serializers.FloatField()
    end = serializers.FloatField()
    expires_at = serializers.DateTimeField()
    expired = serializers.BooleanField()
    created_by_name = serializers.CharField()
    excerpt = serializers.CharField(allow_blank=True)


class FinalistSerializer(serializers.Serializer):
    application = serializers.IntegerField()
    position = serializers.IntegerField()
    candidate = serializers.CharField()
    hidden = serializers.BooleanField()
    stage = FinalistStageSerializer()
    in_process = serializers.BooleanField(help_text="False once hired, rejected or withdrawn.")
    note = serializers.CharField(allow_blank=True)
    screening = ScreeningSerializer()
    scorecards = FinalistScorecardsSerializer()
    clips = ClipSummarySerializer(many=True)
    clip_options = ClipSummarySerializer(
        many=True, help_text="Every clip of this candidate, for whoever edits the terna."
    )


class ShortlistJobSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    hiring_manager = serializers.CharField(allow_null=True)


class DecisionSerializer(serializers.Serializer):
    chosen = serializers.IntegerField()
    reason = serializers.CharField()
    decided_at = serializers.DateTimeField()
    decided_by_name = serializers.CharField()
    sent = serializers.IntegerField(help_text="Closed with the closing email.")
    skipped = serializers.IntegerField(help_text="Closed explicitly without one.")


class ShortlistSerializer(serializers.Serializer):
    job = ShortlistJobSerializer()
    status = serializers.ChoiceField(choices=Shortlist.Status.choices)
    max_finalists = serializers.IntegerField()
    shared_at = serializers.DateTimeField(allow_null=True)
    shared_by_name = serializers.CharField(allow_blank=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    link_expired = serializers.BooleanField()
    path = serializers.CharField(
        allow_null=True, help_text="The link to share; only for whoever shares it."
    )
    can_edit = serializers.BooleanField()
    can_decide = serializers.BooleanField()
    competencies = serializers.ListField(child=serializers.CharField())
    finalists = FinalistSerializer(many=True)
    decision = DecisionSerializer(allow_null=True)


def _clip(clip: Clip, application: Application, language: str) -> dict:
    hidden = blind.hidden(application)
    segments = TranscriptSegment.objects.filter(
        transcript__answer_id=clip.answer_id, end__gt=clip.start, start__lt=clip.end
    ).order_by("position")
    excerpt = " ".join(
        blind.scrub(s.redacted or s.text, application, language) if hidden else s.text
        for s in segments
    )
    return {
        "id": clip.id,
        "path": None if clip.expired else clip_links.path(clip),
        "question": clip.answer.question_text,
        "start": clip.start,
        "end": clip.end,
        "expires_at": clip.expires_at,
        "expired": clip.expired,
        "created_by_name": clip.created_by_name,
        "excerpt": excerpt,
    }


def _scorecards(request: Request, application: Application, names: list[str]) -> dict:
    if scorecards.owed_by(request.user, application):
        return {"owed": True, "sent": 0, "recommendations": [], "competencies": []}
    sent = [
        card
        for card in scorecards.readable(request.user, application)
        if card.status == Scorecard.Status.SUBMITTED
    ]
    order = list(names)
    for card in sent:
        order += [r["name"] for r in card.ratings if r["name"] not in order]
    competencies = []
    for name in order:
        ratings = [
            {
                "interviewer_name": card.interviewer_name,
                "score": r["score"],
                "justification": r["justification"],
            }
            for card in sent
            for r in card.ratings
            if r["name"] == name and r.get("score")
        ]
        scores = [r["score"] for r in ratings]
        competencies.append(
            {
                "name": name,
                "n": len(scores),
                "average": round(mean(scores), 2) if scores else None,
                "low": min(scores) if scores else None,
                "high": max(scores) if scores else None,
                "ratings": ratings,
            }
        )
    return {
        "owed": False,
        "sent": len(sent),
        "recommendations": [
            {
                "interviewer_name": card.interviewer_name,
                "recommendation": card.recommendation,
                "summary": card.summary,
            }
            for card in sent
            if card.recommendation
        ],
        "competencies": competencies,
    }


def describe(request: Request, job: Job, shortlist: Shortlist) -> dict:
    manager = can_manage(request)
    editing = manager and shortlist.status == Shortlist.Status.OPEN
    language = blind.language_of(request)
    names = list(job.competencies.values_list("name", flat=True))
    finalists = []
    rows = (
        shortlist.finalists.select_related(
            "application__candidate", "application__stage", "application__job"
        ).all()
        if shortlist.pk
        else []
    )
    for finalist in rows:
        application = finalist.application
        hidden = blind.hidden(application)
        theirs = Clip.objects.filter(answer__request__application=application).select_related(
            "answer"
        )
        chosen = {clip.id: clip for clip in theirs if clip.id in set(finalist.clips)}
        finalists.append(
            {
                "application": application.id,
                "position": finalist.position,
                "candidate": blind.label(application, language)
                if hidden
                else application.candidate.full_name,
                "hidden": hidden,
                "stage": application.stage,
                "in_process": application.stage.kind not in services.CLOSED_KINDS
                or application.id == shortlist.chosen_id,
                "note": finalist.note,
                "screening": describe_screening(application),
                "scorecards": _scorecards(request, application, names),
                "clips": [
                    _clip(chosen[pk], application, language)
                    for pk in finalist.clips
                    if pk in chosen
                ],
                "clip_options": (
                    [_clip(clip, application, language) for clip in theirs.order_by("-created_at")]
                    if editing
                    else []
                ),
            }
        )
    decision = None
    if shortlist.status == Shortlist.Status.DECIDED:
        decision = {
            "chosen": shortlist.chosen_id,
            "reason": shortlist.reason,
            "decided_at": shortlist.decided_at,
            "decided_by_name": shortlist.decided_by_name,
            "sent": len(shortlist.closure.get("sent", [])),
            "skipped": len(shortlist.closure.get("skipped", [])),
        }
    return {
        "job": {
            "id": job.id,
            "title": job.title,
            "hiring_manager": job.hiring_manager.full_name if job.hiring_manager else None,
        },
        "status": shortlist.status,
        "max_finalists": MAX_FINALISTS,
        "shared_at": shortlist.shared_at,
        "shared_by_name": shortlist.shared_by_name,
        "expires_at": shortlist.expires_at,
        "link_expired": services.link_expired(shortlist),
        "path": services.path(shortlist) if manager and shortlist.pk else None,
        "can_edit": editing,
        "can_decide": shortlist.status == Shortlist.Status.OPEN
        and bool(rows)
        and _on_the_job(request, job),
        "competencies": names,
        "finalists": finalists,
        "decision": decision,
    }


def _on_the_job(request: Request, job: Job) -> bool:
    """Who sees a terna and may decide it: admins and recruiters, and the job's own
    hiring manager. Interviewers judge candidates one by one; they don't decide."""
    membership = current_membership(request)
    if membership is None:
        return False
    if membership.role in MANAGERS:
        return True
    return membership.role == Role.HIRING_MANAGER and job.hiring_manager_id == request.user.id


class ShortlistGone(exceptions.APIException):
    status_code = status.HTTP_410_GONE
    default_detail = "This link to the terna has expired."
    default_code = "shortlist_expired"


# What each refusal means, for the API's readers; the app shows its own copy per code.
MESSAGES = {
    "shortlist_decided": "This terna is already decided.",
    "too_many_finalists": "A terna has at most three finalists.",
    "duplicate_finalist": "Each finalist only once.",
    "not_in_process": "Only candidates still in the process can be chosen.",
    "clip_choice": "Choose up to three of this candidate's own clips.",
    "share_expiry": "Share for 1, 7 or 30 days.",
    "no_finalists": "Add a finalist before sharing.",
    "not_a_finalist": "Choose one of the finalists.",
    "reason_required": "Say why.",
    "closure_incomplete": "Say for everyone else whether they get the closing email.",
    "closure_both": "Someone is both getting the email and not getting it.",
    "closing_missing": "Write the closing email in each candidate's language.",
    "unrendered_variable": "Replace the {{ variables }} before sending.",
}


class Refused(exceptions.APIException):
    """A refusal with a stable `code` and, where it helps, who it's about."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, error: services.ShortlistError) -> None:
        if error.code == "shortlist_decided":
            self.status_code = status.HTTP_409_CONFLICT
        message = MESSAGES.get(error.code, error.code)
        super().__init__({"detail": message, "code": error.code, **error.detail}, error.code)


def _refused(error: services.ShortlistError) -> exceptions.APIException:
    return Refused(error)


class JobShortlistMixin(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)

    def job(self, request: Request, pk) -> Job:
        job = visible_jobs(request).filter(pk=pk).first()
        if job is None:
            raise exceptions.NotFound
        return job

    def readable(self, request: Request, job: Job) -> Shortlist:
        """The terna, as far as the caller may see it. Before it's shared, and after
        its link expired undecided, it's the recruiter's work in progress."""
        shortlist = services.of(job)
        if can_manage(request):
            return shortlist
        decided = shortlist.status == Shortlist.Status.DECIDED
        if shortlist.shared_at is None or (services.link_expired(shortlist) and not decided):
            raise exceptions.NotFound
        return shortlist


# -- Building and sharing ---------------------------------------------------------


class FinalistInputSerializer(serializers.Serializer):
    application = serializers.IntegerField()
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    clips = serializers.ListField(child=serializers.UUIDField(), default=list)


class ShortlistView(JobShortlistMixin):
    @extend_schema(responses={200: ShortlistSerializer}, tags=["shortlists"])
    def get(self, request: Request, pk) -> Response:
        job = self.job(request, pk)
        return Response(
            ShortlistSerializer(describe(request, job, self.readable(request, job))).data
        )

    @extend_schema(
        request=FinalistInputSerializer(many=True),
        responses={200: ShortlistSerializer},
        tags=["shortlists"],
        description="Replace the finalists, in order (at most three).",
    )
    def put(self, request: Request, pk) -> Response:
        job = self.job(request, pk)
        given = FinalistInputSerializer(data=request.data, many=True)
        given.is_valid(raise_exception=True)
        try:
            shortlist = services.set_finalists(job, given.validated_data)
        except services.ShortlistError as error:
            raise _refused(error) from error
        return Response(ShortlistSerializer(describe(request, job, shortlist)).data)


class ShareInputSerializer(serializers.Serializer):
    days = serializers.ChoiceField(choices=services.DAYS, default=7)


class ShareSerializer(serializers.Serializer):
    path = serializers.CharField()
    expires_at = serializers.DateTimeField()


class ShareView(JobShortlistMixin):
    @extend_schema(
        request=ShareInputSerializer, responses={200: ShareSerializer}, tags=["shortlists"]
    )
    def post(self, request: Request, pk) -> Response:
        job = self.job(request, pk)
        given = ShareInputSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        try:
            shortlist = services.share(
                services.of(job), int(given.validated_data["days"]), request.user
            )
        except services.ShortlistError as error:
            raise _refused(error) from error
        return Response(
            ShareSerializer(
                {"path": services.path(shortlist), "expires_at": shortlist.expires_at}
            ).data
        )


class SharedShortlistView(CompanyView):
    """Open a shared terna. Someone outside the company, or who can't see the job,
    finds nothing; an expired link says so and shows nothing."""

    @extend_schema(responses={200: ShortlistSerializer}, tags=["shortlists"])
    def get(self, request: Request, token: str) -> Response:
        named = services.read(token)
        if named is None or named[0] != str(current_company_id()):
            raise exceptions.NotFound
        shortlist = Shortlist.objects.filter(pk=named[1]).first()
        if shortlist is None or shortlist.shared_at is None:
            raise exceptions.NotFound
        job = visible_jobs(request).filter(pk=shortlist.job_id).first()
        if job is None or not _on_the_job(request, job):
            raise exceptions.NotFound
        if services.link_expired(shortlist):
            raise ShortlistGone
        return Response(ShortlistSerializer(describe(request, job, shortlist)).data)


# -- Deciding ---------------------------------------------------------------------


class ClosingPersonSerializer(serializers.Serializer):
    application = serializers.IntegerField()
    candidate = serializers.CharField()
    hidden = serializers.BooleanField()
    stage = FinalistStageSerializer()
    finalist = serializers.BooleanField()
    language = serializers.CharField()


class ClosingDraftSerializer(serializers.Serializer):
    language = serializers.ChoiceField(choices=settings.LANGUAGES)
    subject = serializers.CharField(max_length=200, trim_whitespace=True)
    body = serializers.CharField(max_length=5000, trim_whitespace=True)


class ClosingSerializer(serializers.Serializer):
    people = ClosingPersonSerializer(many=True, help_text="Everyone else still in the process.")
    drafts = ClosingDraftSerializer(many=True)
    variables = serializers.ListField(child=serializers.CharField())


class DecideInputSerializer(serializers.Serializer):
    chosen = serializers.IntegerField()
    reason = serializers.CharField(max_length=3000, trim_whitespace=True)
    send = serializers.ListField(child=serializers.IntegerField(), default=list)
    skip = serializers.ListField(child=serializers.IntegerField(), default=list)
    drafts = ClosingDraftSerializer(many=True, default=list)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True, default=None)


class DecideMixin(JobShortlistMixin):
    # The hiring manager decides too, so writing isn't for managers alone here.
    permission_classes = (IsAuthenticated, IsCompanyMember)

    def decidable(self, request: Request, pk) -> tuple[Job, Shortlist]:
        job = self.job(request, pk)
        if not _on_the_job(request, job):
            raise exceptions.PermissionDenied
        shortlist = self.readable(request, job)
        if not shortlist.pk or not shortlist.finalists.exists():
            raise exceptions.NotFound
        return job, shortlist


class ClosingView(DecideMixin):
    @extend_schema(responses={200: ClosingSerializer}, tags=["shortlists"])
    def get(self, request: Request, pk) -> Response:
        """Who else is still in the process, and the closing email to propose to them."""
        job, shortlist = self.decidable(request, pk)
        language = blind.language_of(request)
        finalists = set(shortlist.finalists.values_list("application_id", flat=True))
        people = list(
            services.active(job).select_related("candidate", "stage", "job").order_by("id")
        )
        drafts = services.closing_drafts(job, people)
        return Response(
            ClosingSerializer(
                {
                    "people": [
                        {
                            "application": a.id,
                            "candidate": blind.label(a, language)
                            if blind.hidden(a)
                            else a.candidate.full_name,
                            "hidden": blind.hidden(a),
                            "stage": a.stage,
                            "finalist": a.id in finalists,
                            "language": services.sending.language_of(a),
                        }
                        for a in people
                    ],
                    "drafts": [
                        {"language": lang, "subject": text.subject, "body": text.body}
                        for lang, text in sorted(drafts.items())
                    ],
                    "variables": list(templates.VARIABLES["rejection"]),
                }
            ).data
        )


class DecideView(DecideMixin):
    @extend_schema(
        request=DecideInputSerializer, responses={200: ShortlistSerializer}, tags=["shortlists"]
    )
    def post(self, request: Request, pk) -> Response:
        """Choose, say why, and close the process for everyone else: each one named
        in `send` (the closing email, at `scheduled_for`) or in `skip` (no email)."""
        job, shortlist = self.decidable(request, pk)
        given = DecideInputSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        data = given.validated_data
        closing = services.Closing(
            texts={d["language"]: templates.Text(d["subject"], d["body"]) for d in data["drafts"]},
            scheduled_for=data["scheduled_for"],
        )
        for text in closing.texts.values():
            try:
                templates.check("rejection", text.subject, text.body)
            except templates.TemplateError as exc:
                raise exceptions.ValidationError(
                    {
                        "drafts": [
                            _("These variables don't exist: %(names)s")
                            % {"names": ", ".join(exc.unknown)}
                        ]
                    },
                    code="unknown_variable",
                ) from exc
        try:
            shortlist = services.decide(
                shortlist,
                chosen_id=data["chosen"],
                reason=data["reason"],
                send=data["send"],
                skip=data["skip"],
                closing=closing,
                user=request.user,
            )
        except services.ShortlistError as error:
            raise _refused(error) from error
        return Response(ShortlistSerializer(describe(request, job, shortlist)).data)
