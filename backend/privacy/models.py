"""How long candidates' data is kept, the notice they accept, and the anonymous
ledger of what was purged."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from jobs.models import Job
from tenancy.models import TenantModel

# Until a company writes its own notice, candidates accept Terna's default one.
DEFAULT_NOTICE_VERSION = "2026-11-25"


class RetentionPolicy(TenantModel):
    """One per company: how many months after an application closes its personal
    data is purged, and how long before that the admins are told."""

    # Rejected, withdrawn or not chosen.
    closed_months = models.PositiveSmallIntegerField(_("months after closing"), default=12)
    # The person hired; 0 keeps them (their file lives with the employer).
    hired_months = models.PositiveSmallIntegerField(_("months after hiring"), default=0)
    notice_days = models.PositiveSmallIntegerField(_("days of notice"), default=7)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)
    updated_by_name = models.CharField(_("updated by"), max_length=150, blank=True)

    class Meta:
        verbose_name = _("retention policy")
        verbose_name_plural = _("retention policies")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(fields=["company"], name="privacy_one_policy"),
        ]

    def __str__(self) -> str:
        return f"{self.closed_months} / {self.hired_months} months"


class PrivacyNotice(TenantModel):
    """A version of the company's privacy notice. Published versions never change:
    each consent records the one the candidate read."""

    version = models.PositiveIntegerField(_("version"))
    body_es = models.TextField(_("text (Spanish)"), max_length=20000)
    body_en = models.TextField(_("text (English)"), max_length=20000, blank=True)
    published_at = models.DateTimeField(_("published at"), auto_now_add=True)
    published_by_name = models.CharField(_("published by"), max_length=150, blank=True)

    class Meta:
        verbose_name = _("privacy notice")
        verbose_name_plural = _("privacy notices")
        ordering = ["-version"]  # noqa: RUF012
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(fields=["company", "version"], name="privacy_notice_once"),
        ]

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        return f"v{self.version}"


class PurgedApplication(TenantModel):
    """What's left of a purged application: nothing about the person, only that it
    existed, for which job, when it closed and when it was purged."""

    class Reason(models.TextChoices):
        CLOSED = "closed", _("Closed")
        HIRED = "hired", _("Hired")

    application_id = models.BigIntegerField(_("application"))
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="+", verbose_name=_("job"))
    reason = models.CharField(_("reason"), max_length=10, choices=Reason.choices)
    closed_at = models.DateTimeField(_("closed at"))
    purged_at = models.DateTimeField(_("purged at"))

    class Meta:
        verbose_name = _("purged application")
        verbose_name_plural = _("purged applications")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(
                fields=["company", "application_id"], name="privacy_purged_once"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} purged {self.purged_at:%Y-%m-%d}"
