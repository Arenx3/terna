from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from interviews.models import Interview
from jobs.models import Job
from tenancy.models import TenantModel

SCORES = (1, 2, 3, 4)


class Competency(TenantModel):
    """Something the job's interviews judge: a name, and what to look for."""

    job = models.ForeignKey(
        Job, on_delete=models.CASCADE, related_name="competencies", verbose_name=_("job")
    )
    name = models.CharField(_("name"), max_length=120)
    guidance = models.TextField(_("what to look for"), max_length=1000, blank=True)
    position = models.PositiveSmallIntegerField(_("position"))

    class Meta:
        verbose_name = _("competency")
        verbose_name_plural = _("competencies")
        ordering = ["position"]  # noqa: RUF012

    def __str__(self) -> str:
        return self.name


class Scorecard(TenantModel):
    """One interviewer's judgment of one interview: each competency from 1 to 4 with
    the evidence for it in writing, and an overall recommendation.

    Ratings are copied with their competency's name, so a scorecard still reads as
    written after the job's competencies change.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        SUBMITTED = "submitted", _("Submitted")

    class Recommendation(models.TextChoices):
        STRONG_YES = "strong_yes", _("Strong yes")
        YES = "yes", _("Yes")
        NO = "no", _("No")
        STRONG_NO = "strong_no", _("Strong no")

    interview = models.ForeignKey(
        Interview, on_delete=models.CASCADE, related_name="scorecards", verbose_name=_("interview")
    )
    interviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("interviewer"),
    )
    interviewer_name = models.CharField(_("interviewer (name)"), max_length=150)
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.DRAFT
    )
    recommendation = models.CharField(
        _("recommendation"), max_length=10, choices=Recommendation.choices, blank=True
    )
    summary = models.TextField(_("summary"), max_length=3000, blank=True)
    # [{"competency": id, "name": str, "score": 1-4 | null, "justification": str}, ...]
    ratings = models.JSONField(_("ratings"), default=list, blank=True)
    # Earlier submitted versions, oldest first, each with when and why it was corrected.
    history = models.JSONField(_("history"), default=list, blank=True)
    submitted_at = models.DateTimeField(_("submitted at"), null=True, blank=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("scorecard")
        verbose_name_plural = _("scorecards")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(
                fields=["interview", "interviewer"], name="scorecards_one_per_interviewer"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.interviewer_name} on {self.interview_id} ({self.status})"
