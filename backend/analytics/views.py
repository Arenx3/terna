"""Analytics over the API. Admins and recruiters see the whole company; hiring
managers, their own jobs. Every figure comes from the projected tables, inside
the company's row-level security like everything else."""

import uuid
from datetime import timedelta

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import exceptions, serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView, IsCompanyAdmin, IsCompanyMember, current_membership
from analytics import alerts, metrics
from analytics.models import FUNNEL, ApplicationFact, QuestionAsk, StageVisit
from candidates import blind
from candidates.models import Application
from jobs.models import AnswerFormat
from jobs.views import CanSeeJobs, visible_jobs
from tenancy.models import Company

PERIODS = (30, 90, 180, 365)
WAITING_SHOWN = 20


class AnalyticsPeriodSerializer(serializers.Serializer):
    days = serializers.IntegerField()
    since = serializers.DateTimeField()
    until = serializers.DateTimeField()


class DurationSerializer(serializers.Serializer):
    n = serializers.IntegerField(help_text="How many it rests on.")
    median_days = serializers.FloatField(allow_null=True)
    p75_days = serializers.FloatField(allow_null=True)


class FunnelStepSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=[(k, k) for k in FUNNEL])
    reached = serializers.IntegerField(help_text="Got to this stage, or a later one.")
    conversion = serializers.FloatField(
        allow_null=True, help_text="Share of the previous stage's that got here."
    )


class StageTimeSerializer(DurationSerializer):
    kind = serializers.ChoiceField(choices=[(k, k) for k in metrics.WAITING_STAGES])


class SourceResultSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=Application.Source.choices)
    applications = serializers.IntegerField()
    interviews = serializers.IntegerField(help_text="Got to an interview, or further.")
    hires = serializers.IntegerField()


class FormatResultSerializer(serializers.Serializer):
    format = serializers.ChoiceField(choices=AnswerFormat.choices)
    offered = serializers.IntegerField(help_text="Questions asked that allowed this format.")
    answered = serializers.IntegerField(help_text="Of those, answered (in any format).")
    chosen = serializers.IntegerField(help_text="Answers given in this format.")


class WaitingCandidateSerializer(serializers.Serializer):
    application = serializers.IntegerField()
    candidate = serializers.CharField()
    job_id = serializers.UUIDField()
    job_title = serializers.CharField()
    since = serializers.DateTimeField(help_text="The candidate's last move.")


class WaitingSerializer(serializers.Serializer):
    days = serializers.IntegerField(help_text="The company's limit; 0 when alerts are off.")
    count = serializers.IntegerField()
    items = WaitingCandidateSerializer(many=True, help_text="The longest waits first.")
    can_configure = serializers.BooleanField()


class AnalyticsSerializer(serializers.Serializer):
    period = AnalyticsPeriodSerializer()
    job = serializers.UUIDField(allow_null=True)
    applications = serializers.IntegerField()
    hires = serializers.IntegerField()
    time_to_hire = DurationSerializer()
    funnel = FunnelStepSerializer(many=True)
    stages = StageTimeSerializer(many=True)
    sources = SourceResultSerializer(many=True)
    formats = FormatResultSerializer(many=True)
    waiting = WaitingSerializer()


def _waiting(request: Request, facts) -> dict:
    days = alerts.alert_days()
    membership = current_membership(request)
    rows = (
        alerts.waiting(days).filter(pk__in=facts.values("pk"))
        if days
        else ApplicationFact.objects.none()
    )
    language = blind.language_of(request)
    items = []
    for fact in rows.select_related("application__candidate", "application__job", "job")[
        :WAITING_SHOWN
    ]:
        application = fact.application
        items.append(
            {
                "application": application.id,
                "candidate": blind.label(application, language)
                if blind.hidden(application)
                else application.candidate.full_name,
                "job_id": fact.job_id,
                "job_title": fact.job.title,
                "since": fact.last_candidate_at,
            }
        )
    return {
        "days": days,
        "count": rows.count(),
        "items": items,
        "can_configure": membership is not None and membership.role == "admin",
    }


class AnalyticsView(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)

    @extend_schema(
        parameters=[
            OpenApiParameter("days", int, enum=list(PERIODS), required=False),
            OpenApiParameter("job", str, required=False, description="One job's figures."),
        ],
        responses={200: AnalyticsSerializer},
        tags=["analytics"],
    )
    def get(self, request: Request) -> Response:
        try:
            days = int(request.query_params.get("days", 90))
        except ValueError:
            days = 0
        if days not in PERIODS:
            raise exceptions.ValidationError({"days": [f"One of {', '.join(map(str, PERIODS))}."]})
        jobs = visible_jobs(request)
        job_id = request.query_params.get("job") or None
        if job_id is not None:
            jobs = jobs.filter(pk=job_id) if _is_uuid(job_id) else jobs.none()
            if not jobs.exists():
                raise exceptions.NotFound
        until = timezone.now()
        scope = metrics.Scope(
            facts=ApplicationFact.objects.filter(job__in=jobs),
            visits=StageVisit.objects.filter(job__in=jobs),
            asks=QuestionAsk.objects.filter(job__in=jobs),
            since=until - timedelta(days=days),
            until=until,
        )
        data = metrics.figures(scope)
        data["period"]["days"] = days
        data["job"] = job_id
        data["waiting"] = _waiting(request, scope.facts)
        return Response(AnalyticsSerializer(data).data)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


class AlertSettingsSerializer(serializers.Serializer):
    days = serializers.IntegerField(
        min_value=0, max_value=60, help_text="Days a candidate may wait; 0 turns alerts off."
    )


class AlertSettingsView(CompanyView):
    """How long a candidate may wait on the team before admins and recruiters hear."""

    permission_classes = (IsAuthenticated, IsCompanyMember, IsCompanyAdmin)

    @extend_schema(
        request=AlertSettingsSerializer,
        responses={200: AlertSettingsSerializer},
        tags=["analytics"],
    )
    def put(self, request: Request) -> Response:
        given = AlertSettingsSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        Company.objects.update(response_alert_days=given.validated_data["days"])
        return Response(AlertSettingsSerializer({"days": alerts.alert_days()}).data)
