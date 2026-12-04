"""Everything Terna keeps about one person in one company, as a ZIP they can read.

`data.json` holds their record, applications, consents, screening, answers and
transcripts, interviews, the panel's evaluations, the team's notes and the emails
sent to them; `files/` holds their résumés and recordings as they were uploaded.
It's built inside the company's row-level security, so nothing of another company
can get in. Third parties stay out: the team's notes and evaluations are given
without who wrote them.
"""

import json
import shutil
import tempfile
import uuid
import zipfile

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from answers.models import Answer
from candidates.models import Application, Candidate, Comment, ConsentRecord
from core.storage import s3_client
from interviews.models import Interview
from messaging.models import EmailMessage
from privacy.models import DataRequest
from scorecards.models import Scorecard
from screening.views import describe_screening
from tenancy.models import Company

README = {
    "es": (
        "Estos son los datos que {company} guarda sobre ti en Terna, al {date}.\n\n"
        "data.json: tu registro, postulaciones, consentimientos, evaluación de requisitos,\n"
        "respuestas y transcripciones, entrevistas, evaluaciones y notas del equipo y los\n"
        "correos que te enviaron.\nfiles/: tus CV y grabaciones, tal como los enviaste.\n"
    ),
    "en": (
        "This is the data {company} keeps about you in Terna, as of {date}.\n\n"
        "data.json: your record, applications, consents, requirement screening,\n"
        "answers and transcripts, interviews, the team's evaluations and notes, and\n"
        "the emails sent to you.\nfiles/: your résumés and recordings, as you sent them.\n"
    ),
}


def _extension(key: str) -> str:
    return key.rsplit(".", 1)[-1] if "." in key else "bin"


def _application(application: Application, files: dict[str, str]) -> dict:
    resume = application.resume
    if resume is not None:
        files[f"files/resume-{application.pk}.{_extension(resume.storage_key)}"] = (
            resume.storage_key
        )
    answers = []
    for answer in Answer.objects.filter(request__application=application).select_related(
        "transcript"
    ):
        recording = None
        if answer.storage_key:
            recording = f"files/answer-{answer.pk}.{_extension(answer.storage_key)}"
            files[recording] = answer.storage_key
        transcript = getattr(answer, "transcript", None)
        answers.append(
            {
                "question": answer.question_text,
                "format": answer.format,
                "text": answer.text,
                "recording": recording,
                "transcript": transcript.text if transcript else "",
            }
        )
    screening = describe_screening(application)
    return {
        "job": {
            "title": application.job.title,
            "location": application.job.location,
        },
        "applied_at": application.created_at,
        "source": application.source,
        "stage": application.stage.name or application.stage.kind,
        "stage_kind": application.stage.kind,
        "in_stage_since": application.stage_entered_at,
        "rejection_reason": application.rejection_reason,
        "resume": (
            f"files/resume-{application.pk}.{_extension(resume.storage_key)}" if resume else None
        ),
        "screening": {
            "status": screening["status"],
            "requirements": [
                {
                    "requirement": item["text"],
                    "kind": item["kind"],
                    "verdict": item["verdict"],
                    "evidence": [e["passage"].text for e in item["evidence"]],
                }
                for item in screening["requirements"]
            ],
        },
        "answers": answers,
        "interviews": [
            {
                "title": interview.title,
                "mode": interview.mode,
                "status": interview.status,
                "starts_at": interview.starts_at,
                "ends_at": interview.ends_at,
            }
            for interview in Interview.objects.filter(application=application)
        ],
        "evaluations": [
            {
                "interview": card.interview.title,
                "recommendation": card.recommendation,
                "summary": card.summary,
                "ratings": [
                    {
                        "competency": r.get("name"),
                        "score": r.get("score"),
                        "justification": r.get("justification"),
                    }
                    for r in card.ratings
                ],
                "sent_at": card.submitted_at,
            }
            for card in Scorecard.objects.filter(
                interview__application=application, status=Scorecard.Status.SUBMITTED
            ).select_related("interview")
        ],
        "notes": [
            {"written_at": comment.created_at, "text": comment.body}
            for comment in Comment.objects.filter(application=application).order_by("created_at")
        ],
        "emails": [
            {
                "subject": email.subject,
                "body": email.body,
                "status": email.status,
                "sent_at": email.sent_at,
            }
            for email in EmailMessage.objects.filter(application=application).order_by("created_at")
        ],
    }


def collect(candidate: Candidate) -> tuple[dict, dict[str, str]]:
    """(the readable record, {path in the ZIP: storage key})."""
    files: dict[str, str] = {}
    applications = (
        Application.objects.filter(candidate=candidate)
        .select_related("job", "stage", "resume")
        .order_by("created_at")
    )
    data = {
        "generated_at": timezone.now(),
        "company": Company.objects.values_list("name", flat=True).get(),
        "person": {
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "language": candidate.language,
            "first_applied_at": candidate.created_at,
        },
        "consents": [
            {
                "privacy_notice": consent.notice_version,
                "purpose": consent.purpose,
                "accepted_at": consent.accepted_at,
                "ip_address": consent.ip_address,
                "browser": consent.user_agent,
            }
            for consent in ConsentRecord.objects.filter(candidate=candidate)
        ],
        "applications": [_application(application, files) for application in applications],
        "data_requests": [
            {
                "reference": request.reference,
                "kind": request.kind,
                "status": request.status,
                "asked_at": request.created_at,
                "due_on": request.due_on,
            }
            for request in DataRequest.objects.filter(candidate=candidate)
        ],
    }
    return data, files


def build(request: DataRequest) -> str:
    """Write the ZIP to storage; returns its key."""
    candidate = request.candidate
    data, files = collect(candidate)
    client = s3_client()
    bucket = settings.STORAGE_BUCKET
    language = request.language if request.language in README else "es"
    key = f"exports/{request.company_id}/{uuid.uuid4()}.zip"
    with tempfile.TemporaryFile() as buffer:
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "README.txt",
                README[language].format(
                    company=data["company"], date=timezone.localdate().isoformat()
                ),
            )
            archive.writestr(
                "data.json",
                json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2),
            )
            for path, storage_key in files.items():
                body = client.get_object(Bucket=bucket, Key=storage_key)["Body"]
                with archive.open(path, "w") as target:
                    shutil.copyfileobj(body, target, 1024 * 1024)
        buffer.seek(0)
        client.upload_fileobj(buffer, bucket, key, ExtraArgs={"ContentType": "application/zip"})
    return key
