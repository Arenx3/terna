"""Applications, for the people who work on the job."""

from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView, IsCompanyMember
from answers.models import AnswerRequest
from candidates import blind, pipeline
from candidates.models import Application, Candidate, Resume
from jobs.models import PipelineStage
from jobs.views import CanSeeJobs, visible_jobs
from scorecards import services as scorecards
from screening.serializers import ScreeningSummarySerializer


class ApplicantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Candidate
        fields = ("id", "full_name", "email", "phone")
        read_only_fields = fields


class ApplicationStageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PipelineStage
        fields = ("id", "name", "kind")
        read_only_fields = fields


class ResumeFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = Resume
        fields = ("filename", "format", "size")
        read_only_fields = fields


class AnswersSummarySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=AnswerRequest.Status.choices)
    expired = serializers.BooleanField()


class ScorecardCountSerializer(serializers.Serializer):
    expected = serializers.IntegerField()
    sent = serializers.IntegerField()


class ApplicationSerializer(serializers.ModelSerializer):
    candidate = ApplicantSerializer(read_only=True)
    stage = ApplicationStageSerializer(read_only=True)
    resume = ResumeFileSerializer(read_only=True, allow_null=True)
    # Null until the résumé has been read and the screening scheduled.
    screening = ScreeningSummarySerializer(read_only=True, allow_null=True)
    # Empty unless the candidate is in a rejected stage.
    rejection_reason = serializers.ChoiceField(
        choices=Application.RejectionReason.choices, allow_blank=True, read_only=True
    )
    # In a blind review the candidate's name and contact data come empty: show
    # "Candidatura #<alias>" instead.
    blind = serializers.SerializerMethodField()
    alias = serializers.SerializerMethodField()
    # Null until the candidate is invited to answer the job's questions.
    answers = serializers.SerializerMethodField()
    # Null until an interview of theirs has happened.
    scorecards = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = (
            "id",
            "candidate",
            "stage",
            "resume",
            "screening",
            "source",
            "created_at",
            "stage_entered_at",
            "rejection_reason",
            "blind",
            "alias",
            "answers",
            "scorecards",
        )
        read_only_fields = fields

    @extend_schema_field(AnswersSummarySerializer(allow_null=True))
    def get_answers(self, application: Application) -> dict | None:
        request = getattr(application, "answer_request", None)
        if request is None:
            return None
        return {"status": request.status, "expired": request.expired}

    @extend_schema_field(ScorecardCountSerializer(allow_null=True))
    def get_scorecards(self, application: Application) -> dict | None:
        from scorecards import services

        expected, sent = services.counts(application)
        return {"expected": expected, "sent": sent} if expected else None

    def get_blind(self, application: Application) -> bool:
        return blind.hidden(application)

    def get_alias(self, application: Application) -> str:
        return blind.code(application)

    def to_representation(self, application: Application) -> dict:
        data = super().to_representation(application)
        return hide_candidate(data) if data["blind"] else data


def hide_candidate(data: dict) -> dict:
    """The application without who it is: no name, contact data or file name."""
    data["candidate"] = {**data["candidate"], "full_name": "", "email": "", "phone": ""}
    if data.get("resume"):
        data["resume"] = {
            **data["resume"],
            "filename": blind.generic_filename(data["resume"]["filename"]),
        }
    return data


class JobApplicationsView(CompanyView):
    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)

    @extend_schema(responses={200: ApplicationSerializer(many=True)}, tags=["applications"])
    def get(self, request: Request, pk) -> Response:
        job = visible_jobs(request).filter(pk=pk).first()
        if job is None:
            raise exceptions.NotFound
        applications = scorecards.with_counts(
            Application.objects.filter(job=job)
            .select_related("candidate", "stage", "resume", "screening", "job", "answer_request")
            .order_by("-created_at")
        )
        return Response(ApplicationSerializer(applications, many=True).data)


class MoveSerializer(serializers.Serializer):
    stage = serializers.IntegerField()
    # Where the caller saw the candidate: protects against concurrent moves.
    from_stage = serializers.IntegerField()
    reason = serializers.ChoiceField(
        choices=Application.RejectionReason.choices, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class StageChanged(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Someone else moved this candidate. The board has been updated."
    default_code = "stage_changed"


class MoveApplicationView(CompanyView):
    """Admins and recruiters move candidates; hiring managers watch their boards."""

    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)

    @extend_schema(
        request=MoveSerializer, responses={200: ApplicationSerializer}, tags=["applications"]
    )
    def post(self, request: Request, pk: int) -> Response:
        application = Application.objects.filter(pk=pk, job__in=visible_jobs(request)).first()
        if application is None:
            raise exceptions.NotFound
        form = MoveSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        stage = PipelineStage.objects.filter(pk=data["stage"], job_id=application.job_id).first()
        if stage is None:
            raise exceptions.ValidationError({"stage": ["Unknown stage."]}, code="unknown_stage")
        try:
            moved = pipeline.move(
                application.id,
                stage,
                expected_stage_id=data["from_stage"],
                reason=data["reason"],
                note=data["note"],
            )
        except pipeline.StageChangedError as exc:
            raise StageChanged from exc
        except pipeline.ReasonRequiredError as exc:
            raise exceptions.ValidationError(
                {"reason": ["Choose why the candidate is rejected."]}, code="reason_required"
            ) from exc
        moved = Application.objects.select_related("candidate", "stage", "resume").get(pk=moved.pk)
        return Response(ApplicationSerializer(moved).data)
