import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils.translation import gettext_lazy as _

from candidates.models import Application
from jobs.models import Job
from tenancy.models import TenantModel

MAX_FINALISTS = 3


class Shortlist(TenantModel):
    """The terna: up to three finalists of a job, side by side, for the hiring manager
    to decide. One per job."""

    class Status(models.TextChoices):
        OPEN = "open", _("Open")
        DECIDED = "decided", _("Decided")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.OneToOneField(
        Job, on_delete=models.CASCADE, related_name="shortlist", verbose_name=_("job")
    )
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.OPEN
    )
    # The shared link works until then; sharing again moves it.
    shared_at = models.DateTimeField(_("shared at"), null=True, blank=True)
    shared_by_name = models.CharField(_("shared by"), max_length=150, blank=True)
    expires_at = models.DateTimeField(_("link expires at"), null=True, blank=True)
    chosen = models.ForeignKey(
        Application,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("chosen"),
    )
    reason = models.TextField(_("why"), max_length=3000, blank=True)
    decided_at = models.DateTimeField(_("decided at"), null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("decided by"),
    )
    decided_by_name = models.CharField(_("decided by (name)"), max_length=150, blank=True)
    # Who else was closed with the decision: {"sent": [ids], "skipped": [ids]}.
    closure = models.JSONField(_("closure"), default=dict, blank=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("shortlist")
        verbose_name_plural = _("shortlists")

    def __str__(self) -> str:
        return f"{self.job_id} ({self.status})"


class Finalist(TenantModel):
    """A candidate in the terna, with the recruiter's note and the clips that make
    their case."""

    shortlist = models.ForeignKey(
        Shortlist, on_delete=models.CASCADE, related_name="finalists", verbose_name=_("shortlist")
    )
    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="+", verbose_name=_("application")
    )
    position = models.PositiveSmallIntegerField(_("position"))
    note = models.TextField(_("note"), max_length=2000, blank=True)
    clips = ArrayField(models.UUIDField(), default=list, blank=True, verbose_name=_("clips"))

    class Meta:
        verbose_name = _("finalist")
        verbose_name_plural = _("finalists")
        ordering = ["position"]  # noqa: RUF012
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(
                fields=["shortlist", "application"], name="shortlists_finalist_once"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} in {self.shortlist_id}"
