"""Answers to a job's questions: the team invites and reads, the candidate answers
through their private link."""

from contextlib import contextmanager

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from answers import media, services
from answers.models import Answer, AnswerRequest
from candidates import blind
from candidates.access import can_manage
from candidates.models import Application
from candidates.profile import ApplicationView
from jobs.models import AnswerFormat, Question
from jobs.public import PublicView
from tenancy.context import tenant_context


class AnswerSerializer(serializers.ModelSerializer):
    # A short-lived link to play the recording; null for text, and in a blind review.
    media_url = serializers.SerializerMethodField()

    class Meta:
        model = Answer
        fields = ("format", "text", "duration_seconds", "media_url", "updated_at")
        read_only_fields = fields

    def get_media_url(self, answer: Answer) -> str | None:
        if not answer.storage_key or self.context.get("hide_media"):
            return None
        return media.playback_url(answer.storage_key, answer.content_type)


class QuestionWithAnswerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    text = serializers.CharField()
    formats = serializers.ListField(child=serializers.ChoiceField(choices=AnswerFormat.choices))
    prep_seconds = serializers.IntegerField()
    max_seconds = serializers.IntegerField()
    max_chars = serializers.IntegerField()
    attempts = serializers.IntegerField()
    # Recording takes started so far, saved or not.
    takes_used = serializers.IntegerField()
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
            "takes_used": services.takes_used(request, q) if request else 0,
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
        hidden = blind.hidden(application)
        # A voice or a face says who someone is: in a blind review, text only.
        data = AnswersStateSerializer(describe(application), context={"hide_media": hidden}).data
        if hidden:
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


class AnswerInputSerializer(serializers.Serializer):
    """A written answer (`text`), or a recording already uploaded (`upload` ticket)."""

    format = serializers.ChoiceField(choices=AnswerFormat.choices)
    text = serializers.CharField(max_length=5000, trim_whitespace=True, required=False)
    upload = serializers.CharField(max_length=1000, required=False)
    duration_seconds = serializers.IntegerField(min_value=1, max_value=900, required=False)

    def validate(self, attrs: dict) -> dict:
        if attrs["format"] == AnswerFormat.TEXT:
            if not attrs.get("text"):
                raise serializers.ValidationError({"text": ["Write your answer."]}, code="blank")
        elif not attrs.get("upload") or not attrs.get("duration_seconds"):
            raise serializers.ValidationError(
                {"upload": ["Upload the recording first."]}, code="upload_required"
            )
        return attrs


# What a take can be recorded in; text is written, not recorded.
RECORDING_FORMATS = [AnswerFormat.AUDIO.value, AnswerFormat.VIDEO.value]


class TakeSerializer(serializers.Serializer):
    format = serializers.ChoiceField(choices=RECORDING_FORMATS)


class RecordingUploadRequestSerializer(serializers.Serializer):
    format = serializers.ChoiceField(choices=RECORDING_FORMATS)
    content_type = serializers.CharField(max_length=100)
    size = serializers.IntegerField(min_value=1)


class RecordingUploadSerializer(serializers.Serializer):
    upload_url = serializers.URLField()
    ticket = serializers.CharField()
    content_type = serializers.CharField()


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


def _question(answer_request: AnswerRequest, question_id: int) -> Question:
    question = Question.objects.filter(
        pk=question_id, job_id=answer_request.application.job_id
    ).first()
    if question is None:
        raise exceptions.NotFound
    return question


class NoTakesLeft(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "You used every take this question allows."
    default_code = "no_takes_left"


class TakeNotStarted(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Start a take before uploading a recording."
    default_code = "take_not_started"


class Refused(exceptions.APIException):
    """A 400 with a `code`, so the candidate's page can say what went wrong."""

    status_code = status.HTTP_400_BAD_REQUEST


@contextmanager
def refusals(question: Question, fmt: str):
    """The reasons the services refuse an answer, as the API says them."""
    try:
        yield
    except services.ClosedError as exc:
        raise Closed from exc
    except services.NoTakesLeftError as exc:
        raise NoTakesLeft from exc
    except services.TakeNotStartedError as exc:
        raise TakeNotStarted from exc
    except services.FormatNotAllowedError as exc:
        raise Refused(
            "This question doesn't take that kind of answer.", "format_not_allowed"
        ) from exc
    except services.TooLongError as exc:
        limit = (
            f"{question.max_chars} characters"
            if fmt == AnswerFormat.TEXT
            else f"{question.max_seconds} seconds"
        )
        raise Refused(f"Keep it under {limit}.", "too_long") from exc


class PublicTakeView(PublicAnswersMixin):
    """A take starts: it counts now, so a reload doesn't give it back."""

    @extend_schema(
        request=TakeSerializer, responses={200: PublicAnswersSerializer}, tags=["answers"]
    )
    def post(self, request: Request, token: str, question_id: int) -> Response:
        company_id, request_id = self.found(token)
        form = TakeSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        fmt = form.validated_data["format"]
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            question = _question(answer_request, question_id)
            with refusals(question, fmt):
                services.start_take(answer_request, question, fmt)
            return Response(self.page(answer_request))


class PublicUploadView(PublicAnswersMixin):
    """Where the browser uploads a recording: a signed URL straight to storage."""

    @extend_schema(
        request=RecordingUploadRequestSerializer,
        responses={201: RecordingUploadSerializer},
        tags=["answers"],
    )
    def post(self, request: Request, token: str, question_id: int) -> Response:
        company_id, request_id = self.found(token)
        form = RecordingUploadRequestSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        fmt = form.validated_data["format"]
        content_type = media.content_type_for(fmt, form.validated_data["content_type"])
        if content_type is None:
            raise Refused("Record in WebM, Ogg or MP4.", "unsupported_recording")
        if form.validated_data["size"] > media.MAX_BYTES[fmt]:
            raise Refused("The recording is too large.", "recording_too_large")
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            question = _question(answer_request, question_id)
            with refusals(question, fmt):
                services.check_recording(answer_request, question, fmt)
            signed = media.ticket(
                request_id=answer_request.id,
                question_id=question.id,
                fmt=fmt,
                content_type=content_type,
                company_id=company_id,
            )
        return Response(
            RecordingUploadSerializer({**signed, "content_type": content_type}).data,
            status=status.HTTP_201_CREATED,
        )


class PublicAnswerView(PublicAnswersMixin):
    """One answer: written here, or a recording uploaded before (`upload` ticket)."""

    @extend_schema(
        request=AnswerInputSerializer, responses={200: PublicAnswersSerializer}, tags=["answers"]
    )
    def put(self, request: Request, token: str, question_id: int) -> Response:
        company_id, request_id = self.found(token)
        form = AnswerInputSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        with tenant_context(company_id):
            answer_request = self.load(request_id)
            question = _question(answer_request, question_id)
            with refusals(question, data["format"]):
                if data["format"] == AnswerFormat.TEXT:
                    services.answer_text(answer_request, question, data["text"])
                else:
                    self.save_recording(answer_request, question, data, company_id)
            return Response(self.page(answer_request))

    def save_recording(self, answer_request, question, data: dict, company_id) -> None:
        try:
            upload = media.read_ticket(
                data["upload"], request_id=answer_request.id, question_id=question.id
            )
            if upload["f"] != data["format"]:
                raise media.InvalidRecordingError("bad_ticket")
            # Refuse before moving the file, so a refusal leaves nothing behind.
            services.check_recording(
                answer_request, question, upload["f"], data["duration_seconds"]
            )
            size = media.inspect(upload["k"], upload["f"], upload["t"])
        except media.InvalidRecordingError as exc:
            raise Refused(
                "This isn't a recording we can use. Record it again.", "invalid_recording"
            ) from exc
        extension = media.CONTENT_TYPES[upload["f"]][upload["t"]]
        key = media.promote(upload["k"], company_id, extension)
        try:
            services.answer_recording(
                answer_request,
                question,
                fmt=upload["f"],
                storage_key=key,
                content_type=upload["t"],
                size=size,
                duration_seconds=data["duration_seconds"],
            )
        except Exception:
            media.discard(key)
            raise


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
