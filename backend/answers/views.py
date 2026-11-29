"""Answers to a job's questions: the team invites and reads, the candidate answers
through their private link."""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from answers import services
from answers.models import Answer, AnswerRequest
from candidates import blind
from candidates.access import can_manage
from candidates.models import Application
from candidates.profile import ApplicationView
from jobs.models import AnswerFormat, Question
from jobs.public import PublicView
from tenancy.context import tenant_context


class AnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Answer
        fields = ("format", "text", "updated_at")
        read_only_fields = fields


class QuestionWithAnswerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    text = serializers.CharField()
    formats = serializers.ListField(child=serializers.ChoiceField(choices=AnswerFormat.choices))
    prep_seconds = serializers.IntegerField()
    max_seconds = serializers.IntegerField()
    max_chars = serializers.IntegerField()
    attempts = serializers.IntegerField()
    answer = AnswerSerializer(allow_null=True)


class AnswersStateSerializer(serializers.Serializer):
    """Where a candidate's answers stand. `status` is null until they're invited."""

    status = serializers.ChoiceField(choices=AnswerRequest.Status.choices, allow_null=True)
    expired = serializers.BooleanField()
    invited_at = serializers.DateTimeField(allow_null=True)
    invited_by = serializers.CharField(allow_blank=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    started_at = serializers.DateTimeField(allow_null=True)
    submitted_at = serializers.DateTimeField(allow_null=True)
    questions = QuestionWithAnswerSerializer(many=True)


def questions_with_answers(application: Application, request: AnswerRequest | None) -> list:
    answers = {a.question_id: a for a in request.answers.all()} if request else {}
    return [
        {
            "id": q.id,
            "text": q.text,
            "formats": q.formats,
            "prep_seconds": q.prep_seconds,
            "max_seconds": q.max_seconds,
            "max_chars": q.max_chars,
            "attempts": q.attempts,
            "answer": answers.get(q.id),
        }
        for q in Question.objects.filter(job_id=application.job_id).order_by("position")
    ]


def describe(application: Application) -> dict:
    request = AnswerRequest.objects.filter(application=application).first()
    return {
        "status": request.status if request else None,
        "expired": bool(request and request.expired),
        "invited_at": request.invited_at if request else None,
        "invited_by": request.invited_by_name if request else "",
        "expires_at": request.expires_at if request else None,
        "started_at": request.started_at if request else None,
        "submitted_at": request.submitted_at if request else None,
        "questions": questions_with_answers(application, request),
    }


class NoQuestions(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This job has no questions yet. Add them in the job's settings."
    default_code = "no_questions"


class AlreadySubmitted(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The candidate already sent their answers."
    default_code = "answers_submitted"


class AnswersView(ApplicationView):
    @extend_schema(responses={200: AnswersStateSerializer}, tags=["applications"])
    def get(self, request: Request, pk: int) -> Response:
        application = self.get_application(request, pk)
        data = AnswersStateSerializer(describe(application)).data
        if blind.hidden(application):
            language = blind.language_of(request)
            for question in data["questions"]:
                if question["answer"]:
                    question["answer"]["text"] = blind.scrub(
                        question["answer"]["text"], application, language
                    )
        return Response(data)


class InviteView(ApplicationView):
    """Send the candidate their link. Again, if they lost it: a new link, same answers."""

    @extend_schema(request=None, responses={201: AnswersStateSerializer}, tags=["applications"])
    def post(self, request: Request, pk: int) -> Response:
        if not can_manage(request):
            raise exceptions.PermissionDenied
        application = self.get_application(request, pk)
        try:
            services.invite(application)
        except services.NoQuestionsError as exc:
            raise NoQuestions from exc
        except services.AlreadySubmittedError as exc:
            raise AlreadySubmitted from exc
        return Response(
            AnswersStateSerializer(describe(application)).data, status=status.HTTP_201_CREATED
        )


# The candidate's side: no account, only the link.


class AnswersCompanySerializer(serializers.Serializer):
    name = serializers.CharField()


class AnswersJobSerializer(serializers.Serializer):
    title = serializers.CharField()
    language = serializers.CharField()


class PublicAnswersSerializer(serializers.Serializer):
    company = AnswersCompanySerializer()
    job = AnswersJobSerializer()
    first_name = serializers.CharField()
    status = serializers.ChoiceField(choices=AnswerRequest.Status.choices)
    expires_at = serializers.DateTimeField()
    questions = QuestionWithAnswerSerializer(many=True)


class TextAnswerSerializer(serializers.Serializer):
    format = serializers.ChoiceField(choices=AnswerFormat.choices)
    text = serializers.CharField(max_length=5000, trim_whitespace=True)


class Expired(exceptions.APIException):
    status_code = status.HTTP_410_GONE
    default_detail = "This link expired. Ask the company for a new one."
    default_code = "answers_expired"


class Closed(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "These answers were already sent."
    default_code = "answers_submitted"


class PublicAnswersMixin(PublicView):
    cacheable = False

    def found(self, token: str) -> tuple[str, int]:
        found = services.lookup(token)
        if found is None:
            raise exceptions.NotFound
        return found

    def load(self, request_id: int) -> AnswerRequest:
        answer_request = AnswerRequest.objects.select_related(
            "application__candidate", "application__job", "company"
        ).get(pk=request_id)
        if answer_request.expired:
            raise Expired
        return answer_request

    def page(self, answer_request: AnswerRequest) -> dict:
        application = answer_request.application
        return PublicAnswersSerializer(
            {
                "company": {"name": answer_request.company.name},
                "job": {"title": application.job.title, "language": application.job.language},
                "first_name": application.candidate.full_name.split(" ")[0],
                "status": answer_request.status,
                "expires_at": answer_request.expires_at,
                "questions": questions_with_answers(application, answer_request),
            }
        ).data


class PublicAnswersView(PublicAnswersMixin):
    @extend_schema(responses={200: PublicAnswersSerializer}, tags=["answers"])
    def get(self, request: Request, token: str) -> Response:
        company_id, request_id = self.found(token)
        with tenant_context(company_id):
            return Response(self.page(self.load(request_id)))


class PublicStartView(PublicAnswersMixin):
    @extend_schema(request=None, responses={200: PublicAnswersSerializer}, tags=["answers"])
    def post(self, request: Request, token: str) -> Response:
        company_id, request_id = self.found(token)
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            try:
                services.start(answer_request)
            except services.ClosedError as exc:
                raise Closed from exc
            return Response(self.page(answer_request))


class PublicAnswerView(PublicAnswersMixin):
    """One answer. Text goes here; audio and video arrive by upload (see #53)."""

    @extend_schema(
        request=TextAnswerSerializer, responses={200: PublicAnswersSerializer}, tags=["answers"]
    )
    def put(self, request: Request, token: str, question_id: int) -> Response:
        company_id, request_id = self.found(token)
        form = TextAnswerSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            question = Question.objects.filter(
                pk=question_id, job_id=answer_request.application.job_id
            ).first()
            if question is None:
                raise exceptions.NotFound
            if form.validated_data["format"] != AnswerFormat.TEXT:
                raise exceptions.ValidationError(
                    {"format": ["Audio and video answers are uploaded, not sent as text."]},
                    code="upload_required",
                )
            try:
                services.answer_text(answer_request, question, form.validated_data["text"])
            except services.ClosedError as exc:
                raise Closed from exc
            except services.FormatNotAllowedError as exc:
                raise exceptions.ValidationError(
                    {"format": ["This question doesn't take written answers."]},
                    code="format_not_allowed",
                ) from exc
            except services.TooLongError as exc:
                raise exceptions.ValidationError(
                    {"text": [f"Keep it under {question.max_chars} characters."]},
                    code="too_long",
                ) from exc
            return Response(self.page(answer_request))


class PublicSubmitView(PublicAnswersMixin):
    @extend_schema(request=None, responses={200: PublicAnswersSerializer}, tags=["answers"])
    def post(self, request: Request, token: str) -> Response:
        company_id, request_id = self.found(token)
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            try:
                services.submit(answer_request)
            except services.ClosedError as exc:
                raise Closed from exc
            except services.MissingAnswersError as exc:
                raise exceptions.ValidationError(
                    {"questions": ["Answer every question before sending."]},
                    code="answers_missing",
                ) from exc
            answer_request.refresh_from_db()
            return Response(self.page(answer_request))


def summary(application: Application) -> dict | None:
    """For the board card: where the answers stand, without loading them."""
    request = getattr(application, "answer_request", None)
    if request is None:
        return None
    expired = request.status != AnswerRequest.Status.SUBMITTED and request.expires_at <= (
        timezone.now()
    )
    return {"status": request.status, "expired": expired}
