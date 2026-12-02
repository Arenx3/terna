"""The candidate portal's API: public, keyed by the signed link, one person at a time."""

from django.core import signing
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from candidates import pipeline, portal
from candidates.models import Application, Candidate
from interviews.models import Interview
from jobs.public import PublicView
from tenancy.context import tenant_context
from tenancy.models import Company


class PortalCompanySerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()


class PortalJobSerializer(serializers.Serializer):
    title = serializers.CharField()
    language = serializers.CharField()


class PortalAnswersSerializer(serializers.Serializer):
    token = serializers.CharField(help_text="Opens `/answers/<token>`.")
    status = serializers.ChoiceField(choices=["invited", "started"])
    expires_at = serializers.DateTimeField()


class PortalClosingSerializer(serializers.Serializer):
    subject = serializers.CharField()
    body = serializers.CharField()
    sent_at = serializers.DateTimeField()


class PortalInterviewSerializer(serializers.Serializer):
    """An interview to pick a time for, or already set. Where it happens shows once
    it's set; who interviews, never."""

    id = serializers.UUIDField()
    title = serializers.CharField()
    duration_minutes = serializers.IntegerField()
    mode = serializers.ChoiceField(choices=Interview.Mode.choices)
    status = serializers.ChoiceField(choices=["awaiting", "scheduled"])
    starts_at = serializers.DateTimeField(allow_null=True)
    ends_at = serializers.DateTimeField(allow_null=True)
    location = serializers.CharField(allow_blank=True)


class PortalApplicationSerializer(serializers.Serializer):
    """One application as its candidate sees it: no stage names, notes or scores."""

    id = serializers.IntegerField()
    job = PortalJobSerializer()
    applied_at = serializers.DateTimeField()
    step = serializers.ChoiceField(choices=portal.STEPS)
    since = serializers.DateTimeField(allow_null=True)
    outcome = serializers.ChoiceField(
        choices=[portal.HIRED, portal.NOT_SELECTED, portal.WITHDRAWN], allow_null=True
    )
    closing = PortalClosingSerializer(allow_null=True)
    answers = PortalAnswersSerializer(allow_null=True)
    interviews = PortalInterviewSerializer(many=True)
    can_withdraw = serializers.BooleanField()


class PortalSerializer(serializers.Serializer):
    company = PortalCompanySerializer()
    first_name = serializers.CharField()
    applications = PortalApplicationSerializer(many=True)


class LinkRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class LinkSentSerializer(serializers.Serializer):
    status = serializers.CharField()


class LinkExpired(exceptions.APIException):
    status_code = status.HTTP_410_GONE
    default_detail = "This link expired. Ask for a new one and we'll email it to you."
    default_code = "portal_link_expired"


class ApplicationFinished(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This application already ended."
    default_code = "application_finished"


def _application(application: Application) -> dict:
    standing = portal.standing(application)
    finished = standing.step == portal.FINISHED
    return {
        "id": application.id,
        "job": {"title": application.job.title, "language": application.job.language},
        "applied_at": application.created_at,
        "step": standing.step,
        "since": standing.since,
        "outcome": standing.outcome,
        "closing": standing.closing.__dict__ if standing.closing else None,
        "answers": None if finished else portal.answers_link(application),
        "interviews": [] if finished else _interviews(application),
        "can_withdraw": application.stage.kind not in portal.ENDED,
    }


def _interviews(application: Application) -> list[dict]:
    rows = application.interviews.exclude(status=Interview.Status.CANCELLED).order_by("created_at")
    return [
        {
            "id": row.id,
            "title": row.title,
            "duration_minutes": row.duration_minutes,
            "mode": row.mode,
            "status": row.status,
            "starts_at": row.starts_at,
            "ends_at": row.ends_at,
            "location": row.location if row.status == Interview.Status.SCHEDULED else "",
        }
        for row in rows
    ]


class PortalView(PublicView):
    cacheable = False

    def person(self, token: str) -> tuple[str, Candidate]:
        try:
            company_id, candidate_id, digest = portal.read(token)
        except portal.ExpiredError as exc:
            raise LinkExpired from exc
        except signing.BadSignature as exc:
            raise exceptions.NotFound from exc
        with tenant_context(company_id):
            candidate = portal.candidate_for(candidate_id, digest)
        if candidate is None:
            raise exceptions.NotFound
        return company_id, candidate

    def page(self, candidate: Candidate) -> dict:
        company = Company.objects.values("name", "slug").get(pk=candidate.company_id)
        applications = candidate.applications.select_related(
            "job", "stage", "answer_request"
        ).order_by("-created_at")
        return PortalSerializer(
            {
                "company": company,
                "first_name": candidate.full_name.split(" ")[0],
                "applications": [_application(application) for application in applications],
            }
        ).data


class PortalPageView(PortalView):
    @extend_schema(responses={200: PortalSerializer}, tags=["portal"])
    def get(self, request: Request, token: str) -> Response:
        company_id, candidate = self.person(token)
        with tenant_context(company_id):
            return Response(self.page(candidate))


class WithdrawView(PortalView):
    @extend_schema(request=None, responses={200: PortalSerializer}, tags=["portal"])
    def post(self, request: Request, token: str, pk: int) -> Response:
        company_id, candidate = self.person(token)
        with tenant_context(company_id):
            application = (
                candidate.applications.select_related("job", "stage", "candidate")
                .filter(pk=pk)
                .first()
            )
            if application is None:
                raise exceptions.NotFound
            try:
                portal.withdraw(application)
            except (portal.FinishedError, pipeline.StageChangedError) as exc:
                raise ApplicationFinished from exc
            return Response(self.page(candidate))


class RenewView(PublicView):
    """A fresh link, by email, for whoever the (even expired) link was for."""

    cacheable = False
    throttle_scope = "portal_link"

    @extend_schema(request=None, responses={202: LinkSentSerializer}, tags=["portal"])
    def post(self, request: Request, token: str) -> Response:
        named = portal.read_expired(token)
        if named is None:
            raise exceptions.NotFound
        company_id, candidate_id, digest = named
        with tenant_context(company_id):
            candidate = portal.candidate_for(candidate_id, digest)
            if candidate is None:
                raise exceptions.NotFound
            portal.send_link(candidate.email)
        return Response({"status": "sent"}, status=status.HTTP_202_ACCEPTED)


class LinkRequestView(PublicView):
    """From the careers page: the link to someone's portal, sent to their address.
    The answer never says whether the address applied."""

    cacheable = False
    throttle_scope = "portal_link"

    @extend_schema(
        request=LinkRequestSerializer, responses={202: LinkSentSerializer}, tags=["portal"]
    )
    def post(self, request: Request, slug: str) -> Response:
        company = self.company(slug)
        form = LinkRequestSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        with tenant_context(company["id"]):
            portal.send_link(form.validated_data["email"])
        return Response({"status": "sent"}, status=status.HTTP_202_ACCEPTED)
