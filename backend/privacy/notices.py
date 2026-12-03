"""The company's privacy notice, versioned: each published version is final, and
each consent names the one the candidate read."""

from django.db import transaction
from django.db.models import Max

from events.models import EventType
from events.outbox import emit
from privacy.models import DEFAULT_NOTICE_VERSION, PrivacyNotice


def current() -> PrivacyNotice | None:
    return PrivacyNotice.objects.order_by("-version").first()


def current_version() -> str:
    """What a candidate accepts today: the company's latest, or Terna's default."""
    notice = current()
    return notice.label if notice else DEFAULT_NOTICE_VERSION


def publish(body_es: str, body_en: str, user) -> PrivacyNotice:
    with transaction.atomic():
        latest = PrivacyNotice.objects.select_for_update().aggregate(n=Max("version"))["n"] or 0
        notice = PrivacyNotice.objects.create(
            version=latest + 1,
            body_es=body_es,
            body_en=body_en,
            published_by_name=user.full_name,
        )
        emit(
            EventType.PRIVACY_NOTICE_PUBLISHED,
            entity_type="privacy_notice",
            entity_id=notice.pk,
            label=notice.label,
            payload={"version": notice.label},
        )
    return notice
