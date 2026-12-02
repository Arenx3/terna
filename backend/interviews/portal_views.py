"""Interviews from the candidate's portal: the free times, taking one, and the
invitation for their calendar."""

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from candidates.models import Candidate
from candidates.portal_views import PortalSerializer, PortalView
from interviews import services, slots
from interviews.models import Interview
from interviews.views import Refused
from messaging import sending
from tenancy.context import tenant_context


class PortalSlotsSerializer(serializers.Serializer):
    starts = serializers.ListField(child=serializers.DateTimeField())
    duration_minutes = serializers.IntegerField()


class BookSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField()
    timezone = serializers.CharField(max_length=64, allow_blank=True, default="")


class PortalInterviewView(PortalView):
    def interview(self, candidate: Candidate, pk) -> Interview:
        interview = (
            Interview.objects.select_related(
                "application__candidate", "application__job", "application__stage"
            )
            .filter(pk=pk, application__candidate=candidate)
            .exclude(status=Interview.Status.CANCELLED)
            .first()
        )
        if interview is None:
            raise exceptions.NotFound
        return interview


class PortalSlotsView(PortalInterviewView):
    @extend_schema(responses={200: PortalSlotsSerializer}, tags=["portal"])
    def get(self, request: Request, token: str, pk) -> Response:
        company_id, candidate = self.person(token)
        with tenant_context(company_id):
            interview = self.interview(candidate, pk)
            return Response(
                PortalSlotsSerializer(
                    {
                        "starts": slots.free_starts(interview),
                        "duration_minutes": interview.duration_minutes,
                    }
                ).data
            )


class PortalBookView(PortalInterviewView):
    @extend_schema(request=BookSerializer, responses={200: PortalSerializer}, tags=["portal"])
    def post(self, request: Request, token: str, pk) -> Response:
        company_id, candidate = self.person(token)
        form = BookSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        with tenant_context(company_id):
            interview = self.interview(candidate, pk)
            try:
                services.book(
                    interview, form.validated_data["starts_at"], form.validated_data["timezone"]
                )
            except services.InterviewError as exc:
                raise Refused(exc.code) from exc
            return Response(self.page(candidate))


class PortalCalendarView(PortalInterviewView):
    """The scheduled interview as a calendar file, to add it by hand."""

    @extend_schema(responses={(200, "text/calendar"): OpenApiTypes.STR}, tags=["portal"])
    def get(self, request: Request, token: str, pk) -> HttpResponse:
        company_id, candidate = self.person(token)
        with tenant_context(company_id):
            interview = self.interview(candidate, pk)
            if interview.status != Interview.Status.SCHEDULED:
                raise exceptions.NotFound
            ics = services.candidate_invitation(
                interview, sending.language_of(interview.application)
            )
        response = HttpResponse(ics, content_type="text/calendar; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="interview.ics"'
        response["Cache-Control"] = "no-store"
        return response
