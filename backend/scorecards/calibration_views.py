"""Calibration over the API: admins and recruiters see the whole team; everyone
else, only themselves."""

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import exceptions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.permissions import CompanyView
from candidates.access import can_manage
from scorecards import calibration
from scorecards.models import Scorecard


class DeviationSerializer(serializers.Serializer):
    n = serializers.IntegerField(help_text="How many scores it rests on.")
    mean = serializers.FloatField(
        allow_null=True, help_text="Above the panel (+) or below it (-), in points."
    )
    low = serializers.FloatField(allow_null=True, help_text="95% interval, lower end.")
    high = serializers.FloatField(allow_null=True, help_text="95% interval, upper end.")


class CompetencyDeviationSerializer(serializers.Serializer):
    name = serializers.CharField()
    deviation = DeviationSerializer()


class InterviewerCalibrationSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    name = serializers.CharField()
    shared = serializers.IntegerField(help_text="Candidates scored with someone else.")
    needed = serializers.IntegerField(help_text="Candidates still missing for a conclusion.")
    deviation = DeviationSerializer(allow_null=True)
    competencies = CompetencyDeviationSerializer(many=True)


class CalibrationSerializer(serializers.Serializer):
    min_shared = serializers.IntegerField()
    interviewers = InterviewerCalibrationSerializer(many=True)


class CalibrationEvidenceSerializer(serializers.Serializer):
    scorecard_id = serializers.IntegerField()
    application_id = serializers.IntegerField()
    job_id = serializers.UUIDField()
    job_title = serializers.CharField()
    candidate = serializers.CharField()
    interview_title = serializers.CharField()
    competency = serializers.CharField()
    score = serializers.IntegerField()
    consensus = serializers.FloatField()
    difference = serializers.FloatField()


def _deviation(value: calibration.Deviation) -> dict:
    return {"n": value.n, "mean": value.mean, "low": value.low, "high": value.high}


class CalibrationMixin(CompanyView):
    def people(self, request: Request) -> list[calibration.Interviewer]:
        scorecards = Scorecard.objects.all()
        job = request.query_params.get("job")
        if job:
            scorecards = scorecards.filter(interview__application__job_id=job)
        everyone = calibration.interviewers(scorecards)
        if can_manage(request):
            return everyone
        return [person for person in everyone if person.user_id == request.user.id]


class CalibrationView(CalibrationMixin):
    @extend_schema(
        parameters=[OpenApiParameter("job", str, description="Only this job's interviews.")],
        responses={200: CalibrationSerializer},
        tags=["scorecards"],
    )
    def get(self, request: Request) -> Response:
        rows = []
        for person in self.people(request):
            rows.append(
                {
                    "user_id": person.user_id,
                    "name": person.name,
                    "shared": person.shared,
                    "needed": person.needed,
                    # No conclusion below the minimum: not even a number to misread.
                    "deviation": _deviation(person.deviation()) if person.enough else None,
                    "competencies": [
                        {"name": name, "deviation": _deviation(person.deviation(name))}
                        for name in person.competencies
                    ]
                    if person.enough
                    else [],
                }
            )
        return Response(
            CalibrationSerializer({"min_shared": calibration.MIN_SHARED, "interviewers": rows}).data
        )


class CalibrationEvidenceView(CalibrationMixin):
    """The scores behind someone's deviation: each, beside the panel's consensus."""

    @extend_schema(
        parameters=[OpenApiParameter("job", str, description="Only this job's interviews.")],
        responses={200: CalibrationEvidenceSerializer(many=True)},
        tags=["scorecards"],
    )
    def get(self, request: Request, user_id) -> Response:
        person = next((p for p in self.people(request) if p.user_id == user_id), None)
        if person is None:
            raise exceptions.NotFound
        rows = [
            {**item.__dict__, "difference": item.difference}
            for item in sorted(person.evidence, key=lambda e: (e.difference, e.candidate))
        ]
        return Response(CalibrationEvidenceSerializer(rows, many=True).data)
