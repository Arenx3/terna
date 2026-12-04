"""Data requests over the API: the person asks from their portal and confirms
from their email; admins answer from their inbox."""

from django.http import HttpResponseRedirect
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.permissions import CompanyView, IsCompanyAdmin, IsCompanyMember
from candidates.models import Application
from candidates.portal_views import PortalView
from candidates.storage import download_url
from jobs.public import PublicView
from privacy import requests
from privacy.models import DataRequest
from tenancy.context import tenant_context
from tenancy.models import Company


class Refused(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT

    def __init__(self, error: requests.RequestError) -> None:
        super().__init__(error.code, error.code)


class PortalRequestSerializer(serializers.Serializer):
    reference = serializers.CharField()
    kind = serializers.ChoiceField(choices=DataRequest.Kind.choices)
    status = serializers.ChoiceField(choices=DataRequest.Status.choices)
    created_at = serializers.DateTimeField()
    due_on = serializers.DateField(allow_null=True)
    resolution = serializers.CharField(allow_blank=True)
    export_url = serializers.CharField(allow_null=True, help_text="While the export lasts.")


class NewRequestSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=DataRequest.Kind.choices)
    details = serializers.CharField(
        max_length=2000, allow_blank=True, default="", trim_whitespace=True
    )


def _export_url(request: DataRequest) -> str | None:
    if not request.export_key or not request.export_expires_at:
        return None
    if request.export_expires_at <= timezone.now():
        return None
    return f"/api/data-requests/export/{requests.export_token(request)}/"


def _portal_item(request: DataRequest) -> dict:
    return {
        "reference": request.reference,
        "kind": request.kind,
        "status": request.status,
        "created_at": request.created_at,
        "due_on": request.due_on,
        "resolution": request.resolution
        if request.status in (DataRequest.Status.RESOLVED, DataRequest.Status.REJECTED)
        else "",
        "export_url": _export_url(request),
    }


class PortalRequestsView(PortalView):
    """The person's requests about their data, and a way to make one."""

    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "data_request"

    def get_throttles(self):
        return [] if self.request.method == "GET" else super().get_throttles()

    @extend_schema(responses={200: PortalRequestSerializer(many=True)}, tags=["portal"])
    def get(self, request: Request, token: str) -> Response:
        company_id, candidate = self.person(token)
        with tenant_context(company_id):
            rows = DataRequest.objects.filter(candidate_id=candidate.pk)
            return Response(PortalRequestSerializer(map(_portal_item, rows), many=True).data)

    @extend_schema(
        request=NewRequestSerializer,
        responses={201: PortalRequestSerializer},
        tags=["portal"],
    )
    def post(self, request: Request, token: str) -> Response:
        company_id, candidate = self.person(token)
        given = NewRequestSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        # Answered in the language they applied in, like every email to them.
        language = candidate.language
        with tenant_context(company_id):
            made = requests.create(
                candidate, given.validated_data["kind"], given.validated_data["details"], language
            )
            data = PortalRequestSerializer(_portal_item(made)).data
        return Response(data, status=status.HTTP_201_CREATED)


class ConfirmedSerializer(serializers.Serializer):
    reference = serializers.CharField()
    kind = serializers.ChoiceField(choices=DataRequest.Kind.choices)
    company = serializers.CharField()
    due_on = serializers.DateField(allow_null=True)


class ConfirmView(PublicView):
    """The link in the confirmation email: the request counts from here."""

    cacheable = False

    @extend_schema(request=None, responses={200: ConfirmedSerializer}, tags=["portal"])
    def post(self, request: Request, token: str) -> Response:
        named = requests.read(token, requests.CONFIRM_SALT, requests.CONFIRM_FOR)
        if named is None:
            raise exceptions.NotFound
        company_id, request_id = named
        with tenant_context(company_id):
            found = DataRequest.objects.filter(pk=request_id).first()
            if found is None:
                raise exceptions.NotFound
            requests.confirm(found)
            return Response(
                ConfirmedSerializer(
                    {
                        "reference": found.reference,
                        "kind": found.kind,
                        "company": Company.objects.values_list("name", flat=True).get(),
                        "due_on": found.due_on,
                    }
                ).data
            )


class ExportDownloadView(PublicView):
    """The export's link: straight to storage, while it lasts."""

    cacheable = False

    @extend_schema(responses={302: None}, tags=["portal"])
    def get(self, request: Request, token: str):
        named = requests.read(token, requests.EXPORT_SALT, requests.EXPORT_DAYS * 24 * 3600)
        if named is None:
            raise exceptions.NotFound
        company_id, request_id = named
        with tenant_context(company_id):
            found = DataRequest.objects.filter(pk=request_id).first()
            if found is None or _export_url(found) is None:
                raise exceptions.NotFound
            filename = f"{found.reference}.zip"
            return HttpResponseRedirect(download_url(found.export_key, filename))


# -- The admins' inbox --------------------------------------------------------------


class RequestApplicationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    job_id = serializers.UUIDField()
    job_title = serializers.CharField()
    stage_kind = serializers.CharField()
    hold_reason = serializers.CharField(allow_blank=True)


class RequestPersonSerializer(serializers.Serializer):
    full_name = serializers.CharField()
    email = serializers.EmailField()
    phone = serializers.CharField(allow_blank=True)
    applications = RequestApplicationSerializer(many=True)


class InboxRequestSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    reference = serializers.CharField()
    kind = serializers.ChoiceField(choices=DataRequest.Kind.choices)
    status = serializers.ChoiceField(choices=DataRequest.Status.choices)
    details = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    received_at = serializers.DateTimeField(allow_null=True)
    lfpdppp_due = serializers.DateField(allow_null=True)
    gdpr_due = serializers.DateField(allow_null=True)
    due_on = serializers.DateField(allow_null=True)
    days_left = serializers.IntegerField(allow_null=True, help_text="Negative: overdue.")
    resolved_at = serializers.DateTimeField(allow_null=True)
    resolved_by_name = serializers.CharField(allow_blank=True)
    resolution = serializers.CharField(allow_blank=True)
    export_url = serializers.CharField(allow_null=True)
    person = RequestPersonSerializer(allow_null=True, help_text="Null once their data is erased.")


def _inbox_item(request: DataRequest) -> dict:
    candidate = request.candidate
    person = None
    if candidate is not None:
        person = {
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "applications": [
                {
                    "id": application.id,
                    "job_id": application.job_id,
                    "job_title": application.job.title,
                    "stage_kind": application.stage.kind,
                    "hold_reason": application.hold_reason,
                }
                for application in Application.objects.filter(candidate=candidate)
                .select_related("job", "stage")
                .order_by("-created_at")
            ],
        }
    days_left = None
    if request.due_on and request.open:
        days_left = (request.due_on - timezone.localdate()).days
    return {
        **{
            field: getattr(request, field)
            for field in (
                "id",
                "reference",
                "kind",
                "status",
                "details",
                "created_at",
                "received_at",
                "lfpdppp_due",
                "gdpr_due",
                "due_on",
                "resolved_at",
                "resolved_by_name",
                "resolution",
            )
        },
        "days_left": days_left,
        "export_url": _export_url(request),
        "person": person,
    }


class InboxMixin(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, IsCompanyAdmin)

    def find(self, pk: int) -> DataRequest:
        found = DataRequest.objects.select_related("candidate").filter(pk=pk).first()
        if found is None:
            raise exceptions.NotFound
        return found


class InboxView(InboxMixin):
    @extend_schema(responses={200: InboxRequestSerializer(many=True)}, tags=["privacy"])
    def get(self, request: Request) -> Response:
        """Confirmed requests: open ones first, soonest deadline first."""
        rows = list(
            DataRequest.objects.exclude(status=DataRequest.Status.UNCONFIRMED).select_related(
                "candidate"
            )
        )
        rows.sort(key=lambda r: (not r.open, r.due_on or timezone.localdate(), -r.pk))
        return Response(InboxRequestSerializer(map(_inbox_item, rows), many=True).data)


class InboxDetailView(InboxMixin):
    @extend_schema(responses={200: InboxRequestSerializer}, tags=["privacy"])
    def get(self, request: Request, pk: int) -> Response:
        return Response(InboxRequestSerializer(_inbox_item(self.find(pk))).data)


class ChangesSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True)


class ResolveSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    changes = ChangesSerializer(required=False)


class RejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000, trim_whitespace=True)


class ActionView(InboxMixin):
    action = ""

    @extend_schema(request=None, responses={200: InboxRequestSerializer}, tags=["privacy"])
    def post(self, request: Request, pk: int) -> Response:
        found = self.find(pk)
        try:
            self.act(request, found)
        except requests.RequestError as exc:
            raise Refused(exc) from exc
        found.refresh_from_db()
        return Response(InboxRequestSerializer(_inbox_item(found)).data)

    def act(self, request: Request, found: DataRequest) -> None:
        raise NotImplementedError


class StartView(ActionView):
    def act(self, request: Request, found: DataRequest) -> None:
        requests.start(found, request.user)


class ResolveView(ActionView):
    @extend_schema(
        request=ResolveSerializer, responses={200: InboxRequestSerializer}, tags=["privacy"]
    )
    def post(self, request: Request, pk: int) -> Response:
        return super().post(request, pk)

    def act(self, request: Request, found: DataRequest) -> None:
        given = ResolveSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        requests.resolve(
            found,
            request.user,
            note=given.validated_data["note"],
            changes=given.validated_data.get("changes"),
        )


class RejectView(ActionView):
    @extend_schema(
        request=RejectSerializer, responses={200: InboxRequestSerializer}, tags=["privacy"]
    )
    def post(self, request: Request, pk: int) -> Response:
        return super().post(request, pk)

    def act(self, request: Request, found: DataRequest) -> None:
        given = RejectSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        requests.reject(found, request.user, given.validated_data["reason"])
