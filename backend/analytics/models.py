"""What analytics read: tables a worker keeps up to date from the outbox's events.

Each table is a projection. It can be thrown away and rebuilt from the audit
log (`manage.py rebuild_analytics`), and every update is idempotent, since the
outbox delivers at least once.
"""

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils.translation import gettext_lazy as _

from candidates.models import Application
from jobs.models import AnswerFormat, Job, StageKind
from tenancy.models import TenantModel

# The stages a candidate goes through on the way to being hired, in order. A job's
# pipeline may skip some; reaching a later one counts as having passed the earlier.
FUNNEL = (
    StageKind.APPLIED,
    StageKind.SCREENING,
    StageKind.INTERVIEW,
    StageKind.OFFER,
    StageKind.HIRED,
)


class ApplicationFact(TenantModel):
    """One application as analytics see it: where it came from, how far it got,
    and who is waiting for whom."""

    application = models.OneToOneField(
        Application,
        # No database link: the record outlives the application when its personal
        # data is purged, so the figures stay the same.
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        primary_key=True,
        related_name="+",
        verbose_name=_("application"),
    )
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="+", verbose_name=_("job"))
    source = models.CharField(_("source"), max_length=20)
    submitted_at = models.DateTimeField(_("submitted at"))
    # The furthest stage of the funnel reached: an index into FUNNEL.
    furthest = models.PositiveSmallIntegerField(_("furthest stage"), default=0)
    hired_at = models.DateTimeField(_("hired at"), null=True, blank=True)
    rejected_at = models.DateTimeField(_("rejected at"), null=True, blank=True)
    withdrawn_at = models.DateTimeField(_("withdrawn at"), null=True, blank=True)
    # The stage move the outcome above comes from.
    last_move_id = models.BigIntegerField(_("last move"), default=0)
    # The candidate's last move (applying, sending answers) and the team's last
    # answer to them (moving, writing, inviting, scheduling).
    last_candidate_at = models.DateTimeField(_("candidate's last move"), null=True, blank=True)
    last_team_at = models.DateTimeField(_("team's last move"), null=True, blank=True)
    # When the team was last told this candidate is waiting.
    alerted_at = models.DateTimeField(_("alerted at"), null=True, blank=True)
    # The application's personal data was purged: this anonymous record stays.
    purged_at = models.DateTimeField(_("purged at"), null=True, blank=True)

    class Meta:
        verbose_name = _("application fact")
        verbose_name_plural = _("application facts")
        indexes = [  # noqa: RUF012
            models.Index(fields=["company", "submitted_at"], name="analytics_fact_submitted"),
            models.Index(fields=["company", "hired_at"], name="analytics_fact_hired"),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} ({FUNNEL[self.furthest]})"

    @property
    def active(self) -> bool:
        return self.hired_at is None and self.rejected_at is None


class StageVisit(TenantModel):
    """A stretch of time an application spent in one stage."""

    application = models.ForeignKey(
        Application,
        # No database link: the record outlives the application when its personal
        # data is purged, so the figures stay the same.
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        related_name="+",
        verbose_name=_("application"),
    )
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="+", verbose_name=_("job"))
    kind = models.CharField(_("kind"), max_length=20, choices=StageKind.choices)
    entered_at = models.DateTimeField(_("entered at"))
    left_at = models.DateTimeField(_("left at"), null=True, blank=True)
    # The event that started it: delivering that event again adds nothing.
    source_event_id = models.BigIntegerField(_("source event"), unique=True)

    class Meta:
        verbose_name = _("stage visit")
        verbose_name_plural = _("stage visits")
        indexes = [  # noqa: RUF012
            models.Index(fields=["company", "left_at"], name="analytics_visit_left"),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} in {self.kind}"


class QuestionAsk(TenantModel):
    """A screening question put to a candidate, in the formats it allowed, and
    whether they answered it (in which)."""

    application = models.ForeignKey(
        Application,
        # No database link: the record outlives the application when its personal
        # data is purged, so the figures stay the same.
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        related_name="+",
        verbose_name=_("application"),
    )
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="+", verbose_name=_("job"))
    # Kept as a number: the question can be deleted, the ask stays counted.
    question_id = models.BigIntegerField(_("question"))
    formats = ArrayField(
        models.CharField(max_length=5, choices=AnswerFormat.choices),
        verbose_name=_("formats"),
        default=list,
    )
    asked_at = models.DateTimeField(_("asked at"))
    answered_at = models.DateTimeField(_("answered at"), null=True, blank=True)
    answered_format = models.CharField(
        _("answered in"), max_length=5, choices=AnswerFormat.choices, blank=True
    )

    class Meta:
        verbose_name = _("question asked")
        verbose_name_plural = _("questions asked")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(
                fields=["application", "question_id"], name="analytics_ask_once"
            ),
        ]
        indexes = [  # noqa: RUF012
            models.Index(fields=["company", "asked_at"], name="analytics_ask_asked"),
        ]

    def __str__(self) -> str:
        return f"{self.question_id} to {self.application_id}"
