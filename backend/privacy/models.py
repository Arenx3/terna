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
        # Erased because the person asked (a cancellation request).
        REQUEST = "request", _("At the person's request")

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


class DataRequest(TenantModel):
    """A person exercising their rights over their data (ARCO under the LFPDPPP;
    access, rectification, erasure and objection under the GDPR).

    The request is the record the company keeps that it answered, and in time:
    once the person's data is erased it keeps no personal data, only what was
    asked, when, by when, and how it ended.
    """

    class Kind(models.TextChoices):
        ACCESS = "access", _("Access")
        RECTIFICATION = "rectification", _("Rectification")
        CANCELLATION = "cancellation", _("Cancellation (erasure)")
        OPPOSITION = "opposition", _("Opposition")

    class Status(models.TextChoices):
        UNCONFIRMED = "unconfirmed", _("Waiting for the email confirmation")
        RECEIVED = "received", _("Received")
        IN_PROGRESS = "in_progress", _("In progress")
        RESOLVED = "resolved", _("Resolved")
        REJECTED = "rejected", _("Rejected")

    reference = models.CharField(_("reference"), max_length=20)
    kind = models.CharField(_("kind"), max_length=15, choices=Kind.choices)
    status = models.CharField(
        _("status"), max_length=15, choices=Status.choices, default=Status.UNCONFIRMED
    )
    candidate = models.ForeignKey(
        "candidates.Candidate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="data_requests",
        verbose_name=_("candidate"),
    )
    # What they ask, in their words: cleared once their data is erased.
    details = models.TextField(_("details"), max_length=2000, blank=True)
    language = models.CharField(_("language"), max_length=5, default="es")
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    received_at = models.DateTimeField(_("received at"), null=True, blank=True)
    # The law's deadlines from receipt; the earlier one is the one to meet.
    lfpdppp_due = models.DateField(_("LFPDPPP deadline"), null=True, blank=True)
    gdpr_due = models.DateField(_("GDPR deadline"), null=True, blank=True)
    due_on = models.DateField(_("due on"), null=True, blank=True)
    warned_at = models.DateTimeField(_("deadline alert sent at"), null=True, blank=True)
    resolved_at = models.DateTimeField(_("resolved at"), null=True, blank=True)
    resolved_by_name = models.CharField(_("resolved by"), max_length=150, blank=True)
    resolution = models.TextField(_("resolution"), max_length=2000, blank=True)
    # Access: the export, while its link lasts.
    export_key = models.CharField(_("export"), max_length=300, blank=True)
    export_expires_at = models.DateTimeField(_("export expires at"), null=True, blank=True)

    class Meta:
        verbose_name = _("data request")
        verbose_name_plural = _("data requests")
        ordering = ["-created_at"]  # noqa: RUF012
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(
                fields=["company", "reference"], name="privacy_request_reference"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference} ({self.kind}, {self.status})"

    @property
    def open(self) -> bool:
        return self.status in (self.Status.RECEIVED, self.Status.IN_PROGRESS)
