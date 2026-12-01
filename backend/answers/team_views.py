"""The team's ways into what candidates said: searching a job's answers, and clips."""

from django.core.cache import cache
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.permissions import CompanyView, IsCompanyMember
from answers import clips, search
from answers.models import Answer, Clip, TranscriptSegment
from answers.views import AnswerSerializer, Refused, scrub_answer
from candidates import blind
from candidates.access import visible_applications
from candidates.models import Application
from candidates.profile import ApplicationView
from jobs.views import CanSeeJobs, visible_jobs
from tenancy.context import current_company_id

# A clip opened again by the same person within this time is one view.
VIEW_SECONDS = 30 * 60


class QuestionRefSerializer(serializers.Serializer):
    id = serializers.IntegerField(allow_null=True)
    number = serializers.IntegerField(allow_null=True)
    text = serializers.CharField()


class SearchResultSerializer(serializers.Serializer):
    """A stretch of an answer that says what was searched: in its words (with where)
    or in other words (with how close, from 0 to 1)."""

    application = serializers.IntegerField()
    candidate = serializers.CharField()
    question = QuestionRefSerializer()
    start = serializers.FloatField()
    end = serializers.FloatField()
    at = serializers.FloatField(help_text="The second the searched words were said.")
    text = serializers.CharField()
    highlights = serializers.ListField(
        child=serializers.ListField(child=serializers.IntegerField(), min_length=2, max_length=2)
    )
    match = serializers.ChoiceField(choices=["words", "meaning"])
    similarity = serializers.FloatField(allow_null=True)


class AnswersSearchSerializer(serializers.Serializer):
    query = serializers.CharField()
    meaning = serializers.ChoiceField(
        choices=["ready", "pending"],
        help_text="`pending`: results by meaning are on their way; ask again shortly.",
    )
    results = SearchResultSerializer(many=True)


class QueryTooShort(exceptions.APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Search for at least two characters."
    default_code = "search_too_short"


def _question(answer: Answer) -> dict:
    position = answer.question.position if answer.question else None
    return {
        "id": answer.question_id,
        "number": None if position is None else position + 1,
        "text": answer.question_text,
    }


def _result(
    segment: TranscriptSegment,
    match: str,
    stems: list[str],
    language: str,
    similarity: float | None = None,
) -> dict:
    answer = segment.transcript.answer
    application = answer.request.application
    hidden = blind.hidden(application)
    text = blind.scrub(segment.redacted, application, language) if hidden else segment.text
    by_words = match == "words"
    return {
        "application": application.id,
        "candidate": (
            blind.label(application, language) if hidden else application.candidate.full_name
        ),
        "question": _question(answer),
        "start": segment.start,
        "end": segment.end,
        "at": search.moment(segment, stems) if by_words else segment.start,
        "text": text,
        "highlights": search.highlights(text, stems) if by_words else [],
        "match": match,
        "similarity": similarity,
    }


class AnswersSearchView(CompanyView):
    """What this job's candidates said about something, in the answers the caller may
    see. A blind review shows who said it as a code, and what they said redacted."""

    permission_classes = (IsAuthenticated, IsCompanyMember, CanSeeJobs)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "answers_search"

    @extend_schema(
        parameters=[OpenApiParameter("q", str, required=True, description="What to look for.")],
        responses={200: AnswersSearchSerializer},
        tags=["applications"],
    )
    def get(self, request: Request, pk) -> Response:
        job = visible_jobs(request).filter(pk=pk).first()
        if job is None:
            raise exceptions.NotFound
        query = search.normalized(request.query_params.get("q", ""))
        if len(query) < 2:
            raise QueryTooShort
        found = search.search(visible_applications(request).filter(job=job), query)
        language = blind.language_of(request)
        stems = search.terms_of(query)
        results = [_result(segment, "words", stems, language) for segment in found.by_words]
        results += [
            _result(segment, "meaning", stems, language, round(1 - segment.distance, 3))
            for segment in found.by_meaning
        ]
        return Response(
            AnswersSearchSerializer(
                {
                    "query": query,
                    "meaning": "ready" if found.meaning_ready else "pending",
                    "results": results,
                }
            ).data
        )


class ClipInputSerializer(serializers.Serializer):
    start = serializers.FloatField(min_value=0)
    end = serializers.FloatField(min_value=0)
    days = serializers.ChoiceField(choices=clips.DAYS, default=7)


class ClipCreatedSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    path = serializers.CharField(help_text="Where the clip opens in the app.")
    start = serializers.FloatField()
    end = serializers.FloatField()
    expires_at = serializers.DateTimeField()


class ClipCreateView(ApplicationView):
    """Share a stretch of an answer with the job's team, until the link expires."""

    @extend_schema(
        request=ClipInputSerializer, responses={201: ClipCreatedSerializer}, tags=["applications"]
    )
    def post(self, request: Request, pk: int, question_id: int) -> Response:
        application = self.get_application(request, pk)
        answer = Answer.objects.filter(
            request__application=application, question_id=question_id
        ).first()
        if answer is None:
            raise exceptions.NotFound
        given = ClipInputSerializer(data=request.data)
        given.is_valid(raise_exception=True)
        data = given.validated_data
        try:
            clip = clips.create(
                application, answer, data["start"], data["end"], int(data["days"]), request.user
            )
        except clips.ClipError as exc:
            raise Refused("This stretch can't be shared as a clip.", exc.code) from exc
        return Response(
            ClipCreatedSerializer(
                {
                    "id": clip.id,
                    "path": clips.path(clip),
                    "start": clip.start,
                    "end": clip.end,
                    "expires_at": clip.expires_at,
                }
            ).data,
            status=status.HTTP_201_CREATED,
        )


class ClipJobSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()


class ClipSerializer(serializers.Serializer):
    """A clip as the team opens it: the answer's media and transcript, from `start` to
    `end`. In a blind review, nothing to play and the text redacted."""

    id = serializers.UUIDField()
    start = serializers.FloatField()
    end = serializers.FloatField()
    expires_at = serializers.DateTimeField()
    created_at = serializers.DateTimeField()
    created_by_name = serializers.CharField()
    job = ClipJobSerializer()
    application = serializers.IntegerField()
    candidate = serializers.CharField()
    hidden = serializers.BooleanField()
    question = QuestionRefSerializer()
    answer = AnswerSerializer()


class ClipExpired(exceptions.APIException):
    status_code = status.HTTP_410_GONE
    default_detail = "This clip has expired."
    default_code = "clip_expired"


class ClipView(CompanyView):
    """Open a shared clip. Someone outside the company, or who can't see the candidate,
    finds nothing; an expired clip says so and shows nothing."""

    @extend_schema(responses={200: ClipSerializer}, tags=["applications"])
    def get(self, request: Request, token: str) -> Response:
        named = clips.read(token)
        if named is None or named[0] != str(current_company_id()):
            raise exceptions.NotFound
        clip = (
            Clip.objects.select_related("answer__question", "answer__request")
            .filter(pk=named[1])
            .first()
        )
        if clip is None or clip.answer.storage_key != clip.storage_key:
            raise exceptions.NotFound
        application: Application | None = (
            visible_applications(request)
            .select_related("job", "candidate")
            .filter(pk=clip.answer.request.application_id)
            .first()
        )
        if application is None:
            raise exceptions.NotFound
        if clip.expired:
            raise ClipExpired
        if cache.add(f"clip-viewed:{clip.id}:{request.user.id}", True, VIEW_SECONDS):
            clips.viewed(clip, application)

        hidden = blind.hidden(application)
        language = blind.language_of(request)
        answer = AnswerSerializer(clip.answer, context={"hide_media": hidden, "team": True}).data
        if hidden:
            scrub_answer(answer, application, language)
        if answer["transcript"]:
            within = [
                segment
                for segment in answer["transcript"]["segments"]
                if segment["end"] > clip.start and segment["start"] < clip.end
            ]
            answer["transcript"]["segments"] = within
            answer["transcript"]["text"] = " ".join(segment["text"] for segment in within)
        return Response(
            {
                "id": str(clip.id),
                "start": clip.start,
                "end": clip.end,
                "expires_at": clip.expires_at,
                "created_at": clip.created_at,
                "created_by_name": clip.created_by_name,
                "job": {"id": str(application.job_id), "title": application.job.title},
                "application": application.id,
                "candidate": (
                    blind.label(application, language)
                    if hidden
                    else application.candidate.full_name
                ),
                "hidden": hidden,
                "question": _question(clip.answer),
                "answer": answer,
            }
        )
