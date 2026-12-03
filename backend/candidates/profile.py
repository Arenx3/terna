"""A candidate's profile, its history and the team's conversation about them."""

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import exceptions, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.models import User
from accounts.permissions import CompanyView
from candidates import blind, collaboration, storage
from candidates.access import can_manage, people_who_can_see, visible_applications
from candidates.models import Application, Comment, Notification
from candidates.views import ApplicationStageSerializer, ResumeFileSerializer, hide_candidate
from events.models import AuditEvent, EventType
from events.outbox import emit
from jobs.models import Job

# Viewing personal data is recorded, but one entry per person and candidate per half hour.
VIEW_RECORD_SECONDS = 30 * 60
TIMELINE_EVENTS = (
    EventType.APPLICATION_SUBMITTED,
    EventType.APPLICATION_STAGE_CHANGED,
    EventType.APPLICATION_WITHDRAWN,
    EventType.APPLICATION_ASSIGNED,
    EventType.EMAIL_SENT,
    EventType.INTERVIEW_REQUESTED,
    EventType.INTERVIEW_SCHEDULED,
    EventType.INTERVIEW_RESCHEDULED,
    EventType.INTERVIEW_CANCELLED,
)


class TeammateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "full_name")
        read_only_fields = fields


class ProfileCandidateSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    full_name = serializers.CharField()
    email = serializers.EmailField()
    phone = serializers.CharField()
    language = serializers.CharField()
    created_at = serializers.DateTimeField()


class ProfileJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = Job
        fields = ("id", "title", "status")
        read_only_fields = fields


class OtherApplicationSerializer(serializers.ModelSerializer):
    job = ProfileJobSerializer(read_only=True)
    stage = ApplicationStageSerializer(read_only=True)

    class Meta:
        model = Application
        fields = ("id", "job", "stage", "created_at")
        read_only_fields = fields


class RevealSerializer(serializers.Serializer):
    at = serializers.DateTimeField(source="revealed_at")
    by = serializers.CharField(source="revealed_by_name")
    reason = serializers.CharField(source="reveal_reason")


class ProfileSerializer(serializers.ModelSerializer):
    candidate = ProfileCandidateSerializer(read_only=True)
    job = ProfileJobSerializer(read_only=True)
    stage = ApplicationStageSerializer(read_only=True)
    resume = ResumeFileSerializer(read_only=True, allow_null=True)
    rejection_reason = serializers.ChoiceField(
        choices=Application.RejectionReason.choices, allow_blank=True, read_only=True
    )
    other_applications = OtherApplicationSerializer(many=True, read_only=True)
    interviewers = TeammateSerializer(many=True, read_only=True)
    team = TeammateSerializer(
        many=True, read_only=True, help_text="People who can open this candidate."
    )
    can_manage = serializers.BooleanField(read_only=True)
    # Blind review: the candidate's name and contact data come empty; see `alias`.
    blind = serializers.SerializerMethodField()
    alias = serializers.SerializerMethodField()
    # Whether the job is in blind review at all, revealed or not.
    blind_review = serializers.BooleanField(source="job.blind_review", read_only=True)
    revealed = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = (
            "id",
            "candidate",
            "job",
            "stage",
            "stage_entered_at",
            "rejection_reason",
            "rejection_note",
            "resume",
            "source",
            "created_at",
            "other_applications",
            "interviewers",
            "team",
            "can_manage",
            "blind",
            "alias",
            "blind_review",
            "revealed",
            "hold_reason",
            "held_at",
            "held_by_name",
        )
        read_only_fields = fields

    def get_blind(self, application: Application) -> bool:
        return blind.hidden(application)

    def get_alias(self, application: Application) -> str:
        return blind.code(application)

    @extend_schema_field(RevealSerializer(allow_null=True))
    def get_revealed(self, application: Application) -> dict | None:
        if application.revealed_at is None:
            return None
        return RevealSerializer(application).data

    def to_representation(self, application: Application) -> dict:
        data = super().to_representation(application)
        if not data["blind"]:
            return data
        language = self.context.get("language", "es")
        data["rejection_note"] = blind.scrub(data["rejection_note"], application, language)
        return hide_candidate(data)


class ResumeLinkSerializer(serializers.Serializer):
    url = serializers.URLField()


class TimelineEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEvent
        fields = ("id", "type", "actor_name", "entity_id", "entity_label", "payload", "occurred_at")
        read_only_fields = fields


class CommentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Comment
        fields = ("id", "author_name", "body", "mentions", "created_at")
        read_only_fields = fields


class NewCommentSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=5000, trim_whitespace=True)
    mentions = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class InterviewersSerializer(serializers.Serializer):
    users = serializers.ListField(child=serializers.UUIDField(), max_length=20)


class NotificationSerializer(serializers.ModelSerializer):
    candidate = serializers.SerializerMethodField()
    job_id = serializers.UUIDField(source="application.job_id", read_only=True)
    job_title = serializers.CharField(source="application.job.title", read_only=True)

    class Meta:
        model = Notification
        fields = (
            "id",
            "kind",
            "actor_name",
            "application",
            "candidate",
            "job_id",
            "job_title",
            "created_at",
            "read_at",
        )
        read_only_fields = fields

    def get_candidate(self, notification: Notification) -> str:
        application = notification.application
        if blind.hidden(application):
            return blind.label(application, self.context.get("language", "es"))
        return application.candidate.full_name


class InboxSerializer(serializers.Serializer):
    unread = serializers.IntegerField()
    items = NotificationSerializer(many=True)


class MarkReadSerializer(serializers.Serializer):
    # Empty: everything.
    ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)


class ApplicationView(CompanyView):
    def get_application(self, request: Request, pk: int) -> Application:
        application = (
            visible_applications(request)
            .select_related("candidate", "job", "stage", "resume")
            .filter(pk=pk)
            .first()
        )
        if application is None:
            raise exceptions.NotFound
        return application


class ProfileView(ApplicationView):
    @extend_schema(responses={200: ProfileSerializer}, tags=["applications"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        key = f"viewed:{application.company_id}:{request.user.id}:{application.id}"
        if cache.add(key, True, VIEW_RECORD_SECONDS):
            emit(
                EventType.CANDIDATE_VIEWED,
                entity_type="application",
                entity_id=application.id,
                label=application.candidate.full_name,
                payload={"job_id": str(application.job_id)},
            )
        return Response(profile_data(request, application))


def profile_data(request: Request, application: Application) -> dict:
    application.other_applications = (
        visible_applications(request)
        .filter(candidate_id=application.candidate_id)
        .exclude(pk=application.pk)
        .select_related("job", "stage")
        .order_by("-created_at")
    )
    application.interviewers = [
        assignment.user
        for assignment in application.assignments.select_related("user").order_by("user__full_name")
    ]
    application.team = people_who_can_see(application)
    application.can_manage = can_manage(request)
    return ProfileSerializer(application, context={"language": blind.language_of(request)}).data


class TimelineView(ApplicationView):
    """What happened to this candidate, across the jobs the caller can see."""

    @extend_schema(responses={200: TimelineEventSerializer(many=True)}, tags=["applications"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        ids = [
            str(app_id)
            for app_id in visible_applications(request)
            .filter(candidate_id=application.candidate_id)
            .values_list("id", flat=True)
        ]
        events = AuditEvent.objects.filter(
            Q(entity_type="application") & Q(entity_id__in=ids) & Q(type__in=TIMELINE_EVENTS)
        ).order_by("-occurred_at")[:200]
        data = TimelineEventSerializer(events, many=True).data
        if blind.hidden(application):
            # The whole timeline is about this person: every label is their name.
            language = blind.language_of(request)
            for event in data:
                hide_in_event(event, application, language)
        return Response(data)


class CommentsView(ApplicationView):
    @extend_schema(responses={200: CommentSerializer(many=True)}, tags=["applications"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        data = CommentSerializer(application.comments.all(), many=True).data
        return Response(scrub_comments(data, application, request))

    @extend_schema(
        request=NewCommentSerializer, responses={201: CommentSerializer}, tags=["applications"]
    )
    def post(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        form = NewCommentSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        comment = collaboration.add_comment(
            application, request.user, form.validated_data["body"], form.validated_data["mentions"]
        )
        [data] = scrub_comments([CommentSerializer(comment).data], application, request)
        return Response(data, status=status.HTTP_201_CREATED)


class InterviewersView(ApplicationView):
    @extend_schema(
        request=InterviewersSerializer,
        responses={200: TeammateSerializer(many=True)},
        tags=["applications"],
    )
    def put(self, request: Request, pk: int) -> Response:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        application = self.get_application(request, pk)
        form = InterviewersSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            people = collaboration.assign_interviewers(application, form.validated_data["users"])
        except collaboration.NotAnInterviewerError as exc:
            raise exceptions.ValidationError(
                {"users": ["Only interviewers can be assigned."]}, code="not_interviewer"
            ) from exc
        return Response(TeammateSerializer(people, many=True).data)


class ResumeView(ApplicationView):
    """A short-lived link to the résumé, to download or to show in the browser."""

    @extend_schema(
        parameters=[OpenApiParameter("inline", bool, description="Open in the browser.")],
        responses={200: ResumeLinkSerializer},
        tags=["applications"],
    )
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        resume = application.resume
        if resume is None:
            raise exceptions.NotFound
        if blind.hidden(application):
            # The file has the name, the photo, the school: it waits for a reveal.
            raise BlindReview
        inline = request.query_params.get("inline") in ("1", "true")
        return Response(
            {"url": storage.download_url(resume.storage_key, resume.filename, inline=inline)}
        )


class InboxView(CompanyView):
    @extend_schema(responses={200: InboxSerializer}, tags=["notifications"])
    def get(self, request: Request) -> Response:
        mine = Notification.objects.filter(recipient_id=request.user.id)
        items = mine.select_related("application__candidate", "application__job").order_by(
            "-created_at"
        )[:30]
        return Response(
            InboxSerializer(
                {"unread": mine.filter(read_at__isnull=True).count(), "items": items},
                context={"language": blind.language_of(request)},
            ).data
        )


class MarkReadView(CompanyView):
    @extend_schema(request=MarkReadSerializer, responses={204: None}, tags=["notifications"])
    def post(self, request: Request) -> Response:
        form = MarkReadSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        unread = Notification.objects.filter(recipient_id=request.user.id, read_at__isnull=True)
        if form.validated_data["ids"]:
            unread = unread.filter(id__in=form.validated_data["ids"])
        unread.update(read_at=timezone.now())
        return Response(status=status.HTTP_204_NO_CONTENT)


class BlindReview(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This job is in blind review. Reveal the candidate to see their file."
    default_code = "blind_review"


def hide_in_event(event: dict, application: Application, language: str) -> dict:
    """A timeline or audit entry about a hidden candidate, without their name."""
    alias = blind.label(application, language)
    event["entity_label"] = alias
    if not event.get("actor_id") and event.get("type") == EventType.APPLICATION_SUBMITTED:
        event["actor_name"] = alias  # they sent the application themselves
    # Free text in the payload (an email's subject, a rejection note) may name them too.
    event["payload"] = _scrub_value(event.get("payload"), application, language)
    return event


def _scrub_value(value, application: Application, language: str):
    if isinstance(value, str):
        return blind.scrub(value, application, language)
    if isinstance(value, dict):
        return {key: _scrub_value(item, application, language) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub_value(item, application, language) for item in value]
    return value


def hide_in_audit(entries: list, request: Request) -> None:
    """Audit log presenter: entries about hidden candidates show their alias."""
    ids = {
        int(entry["entity_id"])
        for entry in entries
        if entry["entity_type"] == "application" and str(entry["entity_id"]).isdigit()
    }
    if not ids:
        return
    hidden = {
        application.id: application
        for application in Application.objects.filter(id__in=ids).select_related("candidate", "job")
        if blind.hidden(application)
    }
    language = blind.language_of(request)
    for entry in entries:
        application = (
            hidden.get(int(entry["entity_id"]))
            if entry["entity_type"] == "application" and str(entry["entity_id"]).isdigit()
            else None
        )
        if application is not None:
            hide_in_event(entry, application, language)


def scrub_comments(comments: list, application: Application, request: Request) -> list:
    if not blind.hidden(application):
        return comments
    language = blind.language_of(request)
    return [
        {**comment, "body": blind.scrub(comment["body"], application, language)}
        for comment in comments
    ]


class RevealRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000)


class NotBlind(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "This candidate isn't hidden: the job isn't in blind review, or they're revealed."
    )
    default_code = "not_blind"


class RevealView(ApplicationView):
    """Show a candidate to the team, in a blind review. Explicit, with a reason, recorded."""

    @extend_schema(
        request=RevealRequestSerializer, responses={200: ProfileSerializer}, tags=["applications"]
    )
    def post(self, request: Request, pk: int) -> Response:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        application = self.get_application(request, pk)
        form = RevealRequestSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        if not blind.hidden(application):
            raise NotBlind
        application.revealed_at = timezone.now()
        application.revealed_by = request.user
        application.revealed_by_name = request.user.full_name
        application.reveal_reason = form.validated_data["reason"]
        application.save(
            update_fields=[
                "revealed_at",
                "revealed_by",
                "revealed_by_name",
                "reveal_reason",
                "updated_at",
            ]
        )
        emit(
            EventType.CANDIDATE_REVEALED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={"job_id": str(application.job_id), "reason": application.reveal_reason},
        )
        return Response(profile_data(request, application))
