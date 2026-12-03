"""Taking a purged person out of the event history, keeping what happened.

The audit log stays append-only. The one change its trigger lets through is a
redaction, declared for the transaction (`app.redacting`), that leaves every
fact of the event as it was (its type, entity, actor id and time) and only
rewrites the label, the actor's name and the payload. The payload keeps what
analytics and the log need, never free text.
"""

from django.db import connection
from django.db.models import Q

from candidates.models import Application
from events.models import AuditEvent, OutboxEvent

REDACTING_SETTING = "app.redacting"

# What a redacted payload keeps: ids, stages, kinds, counts and times. Never names,
# subjects, bodies, questions, reasons in someone's words or email addresses.
KEPT = frozenset(
    {
        "job_id",
        "from",
        "to",
        "stage",
        "source",
        "kind",
        "application_id",
        "interview_id",
        "message_id",
        "answers",
        "must",
        "days",
        "since",
        "expires_at",
        "starts_at",
        "ends_at",
        "duration_minutes",
        "finalists",
        "chosen",
        "sent",
        "skipped",
        "on",
    }
)
REJECTION_CODES = frozenset(Application.RejectionReason.values)


def _stage(value):
    """Stages are the company's own names: kept, but only their id, kind and name."""
    if isinstance(value, dict):
        return {key: value.get(key) for key in ("id", "kind", "name") if key in value}
    return value


def redacted_payload(payload: dict) -> dict:
    kept = {}
    for key, value in (payload or {}).items():
        if key in ("from", "to", "stage"):
            kept[key] = _stage(value)
        elif key in KEPT:
            kept[key] = value
    # A rejection reason is a code from a list, never what someone wrote.
    if (payload or {}).get("reason") in REJECTION_CODES:
        kept["reason"] = payload["reason"]
    kept["purged"] = True
    return kept


def _about(application_id: int) -> Q:
    return Q(entity_type="application", entity_id=str(application_id)) | Q(
        payload__application_id=application_id
    )


def redact_events(application_id: int) -> int:
    """Redact every event about this application, in the outbox and the audit log.
    Runs inside the purge's transaction; running it again changes nothing more."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config(%s, 'on', true)", [REDACTING_SETTING])
    count = 0
    for model in (AuditEvent, OutboxEvent):
        for event in model.objects.filter(_about(application_id)).iterator():
            # A team member who acted keeps their name; a candidate who acted doesn't.
            actor_name = event.actor_name if event.actor_id else ""
            model.objects.filter(pk=event.pk).update(
                entity_label="",
                actor_name=actor_name,
                payload=redacted_payload(event.payload),
            )
            count += 1
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config(%s, 'off', true)", [REDACTING_SETTING])
    return count
