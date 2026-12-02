"""The team's side of interviews: when each person can interview, and asking a
candidate to pick a time with a panel."""

import re
from zoneinfo import available_timezones

from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import exceptions, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.models import User
from accounts.permissions import CompanyView
from candidates.access import can_manage, visible_applications
from candidates.profile import ApplicationView
from interviews import services, slots
from interviews.models import Interview, PanelSeat, Schedule, TimeOff

CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_BLOCKS = 40
ZONES = available_timezones()


class Refused(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT

    def __init__(self, code: str) -> None:
        super().__init__(detail=MESSAGES.get(code, code), code=code)


MESSAGES = {
    "application_finished": "This application already ended.",
    "interview_duration": "An interview lasts between 15 minutes and 4 hours.",
    "interview_window": "Pick dates ahead, at most 60 days apart.",
    "interview_panel": "Pick between 1 and 6 people from the team.",
    "interview_cancelled": "This interview was cancelled.",
    "slot_taken": "That time was just taken. Pick another one.",
}


class BlockSerializer(serializers.Serializer):
    weekday = serializers.IntegerField(min_value=0, max_value=6)
    start = serializers.RegexField(CLOCK)
    end = serializers.RegexField(CLOCK)

    def validate(self, attrs):
        if attrs["start"] >= attrs["end"]:
            raise serializers.ValidationError("A block ends after it starts.", code="block_order")
        return attrs


class ScheduleSerializer(serializers.Serializer):
    timezone = serializers.CharField(max_length=64)
    weekly = BlockSerializer(many=True, max_length=MAX_BLOCKS)

    def validate_timezone(self, value: str) -> str:
        if value not in ZONES:
            raise serializers.ValidationError("Unknown time zone.", code="unknown_timezone")
        return value


class TimeOffSerializer(serializers.ModelSerializer):
    class Meta:
        model = TimeOff
        fields = ("id", "starts_at", "ends_at", "note")
        read_only_fields = ("id",)

    def validate(self, attrs):
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError("Time off ends after it starts.", code="block_order")
        return attrs


class MyScheduleView(CompanyView):
    """The caller's own interview hours in the active company."""

    @extend_schema(responses={200: ScheduleSerializer}, tags=["interviews"])
    def get(self, request: Request) -> Response:
        schedule = Schedule.objects.filter(user=request.user).first()
        data = (
            {"timezone": schedule.timezone, "weekly": schedule.weekly}
            if schedule
            else {"timezone": "America/Mexico_City", "weekly": []}
        )
        return Response(ScheduleSerializer(data).data)

    @extend_schema(
        request=ScheduleSerializer, responses={200: ScheduleSerializer}, tags=["interviews"]
    )
    def put(self, request: Request) -> Response:
        form = ScheduleSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        weekly = sorted(form.validated_data["weekly"], key=lambda b: (b["weekday"], b["start"]))
        Schedule.objects.update_or_create(
            user=request.user,
            defaults={"timezone": form.validated_data["timezone"], "weekly": weekly},
        )
        return Response(ScheduleSerializer({**form.validated_data, "weekly": weekly}).data)


class MyTimeOffView(CompanyView):
    @extend_schema(responses={200: TimeOffSerializer(many=True)}, tags=["interviews"])
    def get(self, request: Request) -> Response:
        rows = TimeOff.objects.filter(user=request.user)
        return Response(TimeOffSerializer(rows, many=True).data)

    @extend_schema(
        request=TimeOffSerializer, responses={201: TimeOffSerializer}, tags=["interviews"]
    )
    def post(self, request: Request) -> Response:
        form = TimeOffSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        row = form.save(user=request.user)
        return Response(TimeOffSerializer(row).data, status=status.HTTP_201_CREATED)


class MyTimeOffItemView(CompanyView):
    @extend_schema(responses={204: None}, tags=["interviews"])
    def delete(self, request: Request, pk: int) -> Response:
        TimeOff.objects.filter(user=request.user, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PanelistSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    full_name = serializers.CharField()


class InterviewSerializer(serializers.ModelSerializer):
    panel = serializers.SerializerMethodField()

    class Meta:
        model = Interview
        fields = (
            "id",
            "title",
            "duration_minutes",
            "mode",
            "location",
            "window_starts_at",
            "window_ends_at",
            "status",
            "starts_at",
            "ends_at",
            "candidate_timezone",
            "panel",
            "created_by_name",
            "created_at",
        )
        read_only_fields = fields

    @extend_schema_field(PanelistSerializer(many=True))
    def get_panel(self, interview: Interview) -> list[dict]:
        people = User.objects.filter(
            pk__in=PanelSeat.objects.filter(interview=interview).values("user_id")
        ).order_by("full_name")
        return PanelistSerializer(people, many=True).data


class NewInterviewSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120)
    duration_minutes = serializers.IntegerField(
        min_value=services.MIN_MINUTES, max_value=services.MAX_MINUTES
    )
    mode = serializers.ChoiceField(choices=Interview.Mode.choices)
    location = serializers.CharField(max_length=500, allow_blank=True, default="")
    panel = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=services.MAX_PANEL
    )
    window_starts_at = serializers.DateTimeField()
    window_ends_at = serializers.DateTimeField()


class ApplicationInterviewsView(ApplicationView):
    @extend_schema(responses={200: InterviewSerializer(many=True)}, tags=["interviews"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        rows = application.interviews.order_by("-created_at")
        return Response(InterviewSerializer(rows, many=True).data)

    @extend_schema(
        request=NewInterviewSerializer, responses={201: InterviewSerializer}, tags=["interviews"]
    )
    def post(self, request: Request, pk: int) -> Response:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        application = self.get_application(request, pk)
        form = NewInterviewSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            interview = services.create(application, **form.validated_data)
        except services.InterviewError as exc:
            raise Refused(exc.code) from exc
        return Response(InterviewSerializer(interview).data, status=status.HTTP_201_CREATED)


class InterviewMixin(CompanyView):
    def interview(self, request: Request, pk) -> Interview:
        interview = (
            Interview.objects.select_related(
                "application__candidate", "application__job", "application__stage"
            )
            .filter(pk=pk, application__in=visible_applications(request))
            .first()
        )
        if interview is None:
            raise exceptions.NotFound
        return interview


class InterviewCancelView(InterviewMixin):
    @extend_schema(request=None, responses={200: InterviewSerializer}, tags=["interviews"])
    def post(self, request: Request, pk) -> Response:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        interview = services.cancel(self.interview(request, pk))
        return Response(InterviewSerializer(interview).data)


class SlotsSerializer(serializers.Serializer):
    starts = serializers.ListField(child=serializers.DateTimeField())
    duration_minutes = serializers.IntegerField()
    without_hours = serializers.ListField(
        child=serializers.CharField(),
        help_text="Interviewers on the panel who haven't set their hours yet.",
    )


class InterviewSlotsView(InterviewMixin):
    """The times the candidate would see: to check before asking."""

    @extend_schema(responses={200: SlotsSerializer}, tags=["interviews"])
    def get(self, request: Request, pk) -> Response:
        interview = self.interview(request, pk)
        missing = slots.missing_hours(interview)
        names = list(
            User.objects.filter(pk__in=missing)
            .order_by("full_name")
            .values_list("full_name", flat=True)
        )
        return Response(
            SlotsSerializer(
                {
                    "starts": slots.free_starts(interview),
                    "duration_minutes": interview.duration_minutes,
                    "without_hours": names,
                }
            ).data
        )
