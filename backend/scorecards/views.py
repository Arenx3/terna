"""Scorecards over the API: the job's competencies, each interviewer's own scorecard,
and what a candidate's panel wrote, as far as the caller may read it."""

from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView, IsCompanyMember
from candidates.access import can_manage
from candidates.profile import ApplicationView
from interviews.views import InterviewMixin
from jobs.views import CanSeeJobs, visible_jobs
from scorecards import services
from scorecards.models import SCORES, Competency, Scorecard

MESSAGES = {
    "not_on_panel": "Only the interview's panel writes scorecards for it.",
    "scorecard_submitted": "This scorecard was already sent. Correct it instead.",
    "scorecard_not_submitted": "Send the scorecard before correcting it.",
    "scorecard_incomplete": "Score every competency, explain each score, and recommend.",
    "interview_not_held": "The interview hasn't happened yet.",
    "reason_required": "Say why you're correcting it.",
    "too_many_competencies": "A job has at most 12 competencies.",
}


class Refused(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT

    def __init__(self, error: services.ScorecardError) -> None:
        detail = {
            "detail": MESSAGES.get(error.code, error.code),
            "code": error.code,
            **error.detail,
        }
        super().__init__(detail=detail, code=error.code)


class CompetencySerializer(serializers.ModelSerializer):
    class Meta:
        model = Competency
        fields = ("id", "name", "guidance")
        read_only_fields = ("id",)


class CompetencyItemSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    guidance = serializers.CharField(max_length=1000, allow_blank=True, default="")


class CompetenciesView(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)

    def job(self, request: Request, pk):
        job = visible_jobs(request).filter(pk=pk).first()
        if job is None:
            raise exceptions.NotFound
        return job

    @extend_schema(responses={200: CompetencySerializer(many=True)}, tags=["scorecards"])
    def get(self, request: Request, pk) -> Response:
        job = self.job(request, pk)
        return Response(CompetencySerializer(job.competencies.all(), many=True).data)

    @extend_schema(
        request=CompetencyItemSerializer(many=True),
        responses={200: CompetencySerializer(many=True)},
        tags=["scorecards"],
    )
    def put(self, request: Request, pk) -> Response:
        job = self.job(request, pk)
        form = CompetencyItemSerializer(data=request.data, many=True)
        form.is_valid(raise_exception=True)
        try:
            rows = services.set_competencies(job, form.validated_data)
        except services.ScorecardError as exc:
            raise Refused(exc) from exc
        return Response(CompetencySerializer(rows, many=True).data)


class RatingSerializer(serializers.Serializer):
    competency = serializers.IntegerField()
    name = serializers.CharField(read_only=True)
    guidance = serializers.CharField(read_only=True)
    score = serializers.ChoiceField(choices=SCORES, allow_null=True, required=False)
    justification = serializers.CharField(
        max_length=2000, allow_blank=True, required=False, trim_whitespace=False
    )


class VersionSerializer(serializers.Serializer):
    submitted_at = serializers.DateTimeField(allow_null=True)
    corrected_at = serializers.DateTimeField()
    reason = serializers.CharField()
    recommendation = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)
    ratings = RatingSerializer(many=True)


class ScorecardInterviewSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    starts_at = serializers.DateTimeField(allow_null=True)


class ScorecardSerializer(serializers.ModelSerializer):
    interview = ScorecardInterviewSerializer(read_only=True)
    ratings = RatingSerializer(many=True, read_only=True)
    history = VersionSerializer(many=True, read_only=True)
    mine = serializers.SerializerMethodField()

    class Meta:
        model = Scorecard
        fields = (
            "id",
            "interview",
            "interviewer_name",
            "mine",
            "status",
            "recommendation",
            "summary",
            "ratings",
            "history",
            "submitted_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_mine(self, scorecard: Scorecard) -> bool:
        return scorecard.interviewer_id == self.context["request"].user.id


class ScorecardInputSerializer(serializers.Serializer):
    ratings = RatingSerializer(many=True, required=False)
    recommendation = serializers.ChoiceField(
        choices=Scorecard.Recommendation.choices, allow_blank=True, required=False
    )
    summary = serializers.CharField(
        max_length=3000, allow_blank=True, required=False, trim_whitespace=False
    )


class CorrectionSerializer(ScorecardInputSerializer):
    reason = serializers.CharField(max_length=500)


class MyScorecardMixin(InterviewMixin):
    def mine(self, request: Request, pk) -> Scorecard:
        interview = self.interview(request, pk)
        try:
            return services.scorecard_for(interview, request.user)
        except services.ScorecardError as exc:
            raise exceptions.PermissionDenied(MESSAGES[exc.code]) from exc

    def respond(self, request: Request, scorecard: Scorecard) -> Response:
        return Response(ScorecardSerializer(scorecard, context={"request": request}).data)


class MyScorecardView(MyScorecardMixin):
    """The caller's own scorecard for an interview: read, and saved as they write."""

    @extend_schema(responses={200: ScorecardSerializer}, tags=["scorecards"])
    def get(self, request: Request, pk) -> Response:
        return self.respond(request, self.mine(request, pk))

    @extend_schema(
        request=ScorecardInputSerializer, responses={200: ScorecardSerializer}, tags=["scorecards"]
    )
    def put(self, request: Request, pk) -> Response:
        scorecard = self.mine(request, pk)
        form = ScorecardInputSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            services.save_draft(scorecard, form.validated_data)
        except services.ScorecardError as exc:
            raise Refused(exc) from exc
        return self.respond(request, scorecard)


class SubmitScorecardView(MyScorecardMixin):
    @extend_schema(
        request=ScorecardInputSerializer, responses={200: ScorecardSerializer}, tags=["scorecards"]
    )
    def post(self, request: Request, pk) -> Response:
        scorecard = self.mine(request, pk)
        form = ScorecardInputSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            services.submit(scorecard, form.validated_data)
        except services.ScorecardError as exc:
            raise Refused(exc) from exc
        return self.respond(request, scorecard)


class CorrectScorecardView(MyScorecardMixin):
    @extend_schema(
        request=CorrectionSerializer, responses={200: ScorecardSerializer}, tags=["scorecards"]
    )
    def post(self, request: Request, pk) -> Response:
        scorecard = self.mine(request, pk)
        form = CorrectionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = dict(form.validated_data)
        reason = data.pop("reason")
        try:
            services.correct(scorecard, data, reason)
        except services.ScorecardError as exc:
            raise Refused(exc) from exc
        return self.respond(request, scorecard)


class ProgressSerializer(serializers.Serializer):
    interview = ScorecardInterviewSerializer()
    sent = serializers.ListField(child=serializers.CharField())
    waiting = serializers.ListField(child=serializers.CharField())


class PanelScorecardsSerializer(serializers.Serializer):
    owed = serializers.BooleanField(
        help_text="The caller still owes a scorecard: until they send it, they see only their own."
    )
    competencies = CompetencySerializer(many=True)
    progress = ProgressSerializer(many=True)
    scorecards = ScorecardSerializer(many=True)
    can_manage = serializers.BooleanField()


class ApplicationScorecardsView(ApplicationView):
    """What the candidate's panel wrote, as far as the caller may read it."""

    @extend_schema(responses={200: PanelScorecardsSerializer}, tags=["scorecards"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        return Response(
            PanelScorecardsSerializer(
                {
                    "owed": services.owed_by(request.user, application),
                    "competencies": application.job.competencies.all(),
                    "progress": [
                        {"interview": row.interview, "sent": row.sent, "waiting": row.waiting}
                        for row in services.progress(application)
                    ],
                    "scorecards": services.readable(request.user, application),
                    "can_manage": can_manage(request),
                },
                context={"request": request},
            ).data
        )
