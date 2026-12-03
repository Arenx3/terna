"""Privacy over the API: the retention policy and what it's about to purge (admins),
legal holds (admins and recruiters), and the company's notice (public)."""

from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView, IsCompanyAdmin, IsCompanyMember
from candidates import blind
from candidates.access import can_manage
from candidates.models import Application
from candidates.profile import ApplicationView
from events.models import EventType
from events.outbox import emit
from jobs.models import StageKind
from jobs.public import PublicView
from privacy import notices, retention
from privacy.models import DEFAULT_NOTICE_VERSION, PurgedApplication
from tenancy.context import tenant_context

UPCOMING_SHOWN = 50


class PolicySerializer(serializers.Serializer):
    closed_months = serializers.IntegerField(min_value=1, max_value=120)
    hired_months = serializers.IntegerField(
        min_value=0, max_value=240, help_text="0 keeps the people hired."
    )
    notice_days = serializers.IntegerField(min_value=1, max_value=60)


class RetainedSerializer(serializers.Serializer):
    application = serializers.IntegerField()
    candidate = serializers.CharField()
    job_id = serializers.UUIDField()
    job_title = serializers.CharField()
    outcome = serializers.ChoiceField(choices=["hired", "closed"])
    closed_at = serializers.DateTimeField()
    purge_on = serializers.DateField(allow_null=True, help_text="Null while on hold.")
    hold_reason = serializers.CharField(allow_blank=True)
    held_by_name = serializers.CharField(allow_blank=True)
    held_at = serializers.DateTimeField(allow_null=True)


class PurgeDaySerializer(serializers.Serializer):
    day = serializers.DateField()
    count = serializers.IntegerField()


class NoticeSerializer(serializers.Serializer):
    version = serializers.CharField()
    custom = serializers.BooleanField(help_text="False: Terna's default notice.")
    body_es = serializers.CharField(allow_blank=True)
    body_en = serializers.CharField(allow_blank=True)
    published_at = serializers.DateTimeField(allow_null=True)
    published_by_name = serializers.CharField(allow_blank=True)


class PublicNoticeSerializer(serializers.Serializer):
    version = serializers.CharField()
    custom = serializers.BooleanField(help_text="False: Terna's default notice.")
    body_es = serializers.CharField(allow_blank=True)
    body_en = serializers.CharField(allow_blank=True)
    published_at = serializers.DateTimeField(allow_null=True)


class PrivacySettingsSerializer(serializers.Serializer):
    policy = PolicySerializer()
    upcoming = RetainedSerializer(many=True, help_text="Due within the notice, soonest first.")
    held = RetainedSerializer(many=True)
    purged = PurgeDaySerializer(many=True, help_text="The last purges, by day.")
    notice = NoticeSerializer()


def notice_data() -> dict:
    notice = notices.current()
    if notice is None:
        return {
            "version": DEFAULT_NOTICE_VERSION,
            "custom": False,
            "body_es": "",
            "body_en": "",
            "published_at": None,
            "published_by_name": "",
        }
    return {
        "version": notice.label,
        "custom": True,
        "body_es": notice.body_es,
        "body_en": notice.body_en,
        "published_at": notice.published_at,
        "published_by_name": notice.published_by_name,
    }


def _retained(request: Request, application: Application, rules, now) -> dict:
    hired = application.stage.kind == StageKind.HIRED
    months = rules.hired_months if hired else rules.closed_months
    purge_on = None
    if not application.hold_reason and months:
        due_on = application.stage_entered_at + relativedelta(months=months)
        warned = application.purge_warned_at or now
        purge_on = max(due_on, warned + timedelta(days=rules.notice_days)).date()
    language = blind.language_of(request)
    return {
        "application": application.id,
        "candidate": blind.label(application, language)
        if blind.hidden(application)
        else application.candidate.full_name,
        "job_id": application.job_id,
        "job_title": application.job.title,
        "outcome": "hired" if hired else "closed",
        "closed_at": application.stage_entered_at,
        "purge_on": purge_on,
        "hold_reason": application.hold_reason,
        "held_by_name": application.held_by_name,
        "held_at": application.held_at,
    }


class PrivacySettingsView(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, IsCompanyAdmin)

    def describe(self, request: Request) -> dict:
        now = timezone.now()
        rules = retention.policy()
        upcoming = retention.due(now + timedelta(days=rules.notice_days), rules)[:UPCOMING_SHOWN]
        held = (
            Application.objects.exclude(hold_reason="")
            .select_related("stage", "job", "candidate")
            .order_by("-held_at")
        )
        purged = (
            PurgedApplication.objects.annotate(day=TruncDate("purged_at"))
            .values("day")
            .annotate(count=Count("pk"))
            .order_by("-day")[:12]
        )
        return {
            "policy": rules,
            "upcoming": [_retained(request, a, rules, now) for a in upcoming],
            "held": [_retained(request, a, rules, now) for a in held],
            "purged": list(purged),
            "notice": notice_data(),
        }

    @extend_schema(responses={200: PrivacySettingsSerializer}, tags=["privacy"])
    def get(self, request: Request) -> Response:
        return Response(PrivacySettingsSerializer(self.describe(request)).data)

    @extend_schema(
        request=PolicySerializer, responses={200: PrivacySettingsSerializer}, tags=["privacy"]
    )
    def put(self, request: Request) -> Response:
        """Change the policy. Whatever it makes due is announced before any purge."""
        given = PolicySerializer(data=request.data)
        given.is_valid(raise_exception=True)
        rules = retention.policy()
        for field, value in given.validated_data.items():
            setattr(rules, field, value)
        rules.updated_by_name = request.user.full_name
        rules.save()
        emit(
            EventType.PRIVACY_RETENTION_CHANGED,
            entity_type="company",
            entity_id=str(rules.company_id),
            payload=dict(given.validated_data),
        )
        return Response(PrivacySettingsSerializer(self.describe(request)).data)


class NoticeInputSerializer(serializers.Serializer):
    body_es = serializers.CharField(max_length=20000, trim_whitespace=True)
    body_en = serializers.CharField(
        max_length=20000, trim_whitespace=True, allow_blank=True, default=""
    )


class NoticeView(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, IsCompanyAdmin)

    @extend_schema(
        request=NoticeInputSerializer, responses={201: NoticeSerializer}, tags=["privacy"]
    )
    def post(self, request: Request) -> Response:
        """Publish a new version. Candidates applying from now on accept this one."""
        given = NoticeInputSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        notices.publish(
            given.validated_data["body_es"], given.validated_data["body_en"], request.user
        )
        return Response(NoticeSerializer(notice_data()).data, status=201)


class HoldInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000, trim_whitespace=True)


class HoldSerializer(serializers.Serializer):
    hold_reason = serializers.CharField(allow_blank=True)
    held_at = serializers.DateTimeField(allow_null=True)
    held_by_name = serializers.CharField(allow_blank=True)


class HoldView(ApplicationView):
    """Keep an application past the retention policy for a legal reason, or stop."""

    def editable(self, request: Request, pk: int) -> Application:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        return self.get_application(request, pk)

    @extend_schema(request=HoldInputSerializer, responses={200: HoldSerializer}, tags=["privacy"])
    def post(self, request: Request, pk: int) -> Response:
        application = self.editable(request, pk)
        given = HoldInputSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        retention.hold(application, given.validated_data["reason"], request.user)
        return Response(HoldSerializer(application).data)

    @extend_schema(request=None, responses={200: HoldSerializer}, tags=["privacy"])
    def delete(self, request: Request, pk: int) -> Response:
        application = self.editable(request, pk)
        retention.release(application)
        return Response(HoldSerializer(application).data)


class PublicNoticeView(PublicView):
    """The notice candidates accept when applying: the company's, or Terna's."""

    # Never served stale: the apply form asks for the version shown here.
    cacheable = False

    @extend_schema(responses={200: PublicNoticeSerializer}, tags=["careers"])
    def get(self, request: Request, slug: str) -> Response:
        company = self.company(slug)
        with tenant_context(company["id"]):
            return Response(PublicNoticeSerializer(notice_data()).data)
