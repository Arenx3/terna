import uuid

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeBoundary, RangeOperators
from django.db import models
from django.db.models import Func, Q
from django.utils.translation import gettext_lazy as _

from candidates.models import Application
from tenancy.models import TenantModel


class TsTzRange(Func):
    function = "TSTZRANGE"
    output_field = DateTimeRangeField()


class Schedule(TenantModel):
    """When someone on the team can interview: weekly hours, in their own time zone."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("person"),
    )
    timezone = models.CharField(_("time zone"), max_length=64, default="America/Mexico_City")
    # [{"weekday": 0 (Monday) to 6, "start": "09:00", "end": "13:00"}, ...]
    weekly = models.JSONField(_("weekly hours"), default=list, blank=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("schedule")
        verbose_name_plural = _("schedules")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(fields=["company", "user"], name="interviews_schedule_once"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} ({self.timezone})"


class TimeOff(TenantModel):
    """A stretch someone can't interview, whatever their weekly hours say."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("person"),
    )
    starts_at = models.DateTimeField(_("starts at"))
    ends_at = models.DateTimeField(_("ends at"))
    note = models.CharField(_("note"), max_length=200, blank=True)

    class Meta:
        verbose_name = _("time off")
        verbose_name_plural = _("time off")
        ordering = ["starts_at"]  # noqa: RUF012
        constraints = [  # noqa: RUF012
            models.CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")), name="interviews_timeoff_order"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} off {self.starts_at:%Y-%m-%d}"


class Interview(TenantModel):
    """An interview with a panel. The candidate picks the time from their portal, among
    the times the whole panel is free; its id is the calendar event's UID."""

    class Status(models.TextChoices):
        AWAITING = "awaiting", _("Waiting for the candidate to pick a time")
        SCHEDULED = "scheduled", _("Scheduled")
        CANCELLED = "cancelled", _("Cancelled")

    class Mode(models.TextChoices):
        VIDEO = "video", _("Video call")
        IN_PERSON = "in_person", _("In person")
        PHONE = "phone", _("Phone")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="interviews",
        verbose_name=_("application"),
    )
    title = models.CharField(_("title"), max_length=120)
    duration_minutes = models.PositiveSmallIntegerField(_("duration in minutes"))
    mode = models.CharField(_("mode"), max_length=10, choices=Mode.choices)
    # A video link, an address or a phone number, as the recruiter wrote it.
    location = models.CharField(_("where"), max_length=500, blank=True)
    # The times the candidate may pick from, inclusive of the start.
    window_starts_at = models.DateTimeField(_("from"))
    window_ends_at = models.DateTimeField(_("until"))
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.AWAITING
    )
    starts_at = models.DateTimeField(_("starts at"), null=True, blank=True)
    ends_at = models.DateTimeField(_("ends at"), null=True, blank=True)
    # The candidate's, from their browser when they picked: their emails read in it.
    candidate_timezone = models.CharField(_("candidate's time zone"), max_length=64, blank=True)
    # Bumped by every change a calendar must apply to the event it already has.
    sequence = models.PositiveIntegerField(_("calendar sequence"), default=0)
    reminded_at = models.DateTimeField(_("reminded at"), null=True, blank=True)
    # When whoever hadn't sent their scorecard a day after was reminded.
    scorecards_reminded_at = models.DateTimeField(
        _("scorecards reminded at"), null=True, blank=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
        verbose_name=_("created by"),
    )
    created_by_name = models.CharField(_("created by (name)"), max_length=150, blank=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("interview")
        verbose_name_plural = _("interviews")
        ordering = ["created_at"]  # noqa: RUF012
        constraints = [  # noqa: RUF012
            models.CheckConstraint(
                condition=Q(window_ends_at__gt=models.F("window_starts_at")),
                name="interviews_window_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.status})"


class PanelSeat(TenantModel):
    """One interviewer's place in an interview, and the time it holds on their
    calendar. The database refuses two holds of the same person that overlap, so two
    candidates booking at once can't both get them."""

    interview = models.ForeignKey(
        Interview, on_delete=models.CASCADE, related_name="seats", verbose_name=_("interview")
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("interviewer"),
    )
    # Empty until the candidate picks a time; emptied again if it's cancelled.
    starts_at = models.DateTimeField(_("starts at"), null=True, blank=True)
    ends_at = models.DateTimeField(_("ends at"), null=True, blank=True)

    class Meta:
        verbose_name = _("panel seat")
        verbose_name_plural = _("panel seats")
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["interview", "user"], name="interviews_seat_once"),
            ExclusionConstraint(
                name="interviews_seat_no_overlap",
                expressions=[
                    ("user", RangeOperators.EQUAL),
                    (TsTzRange("starts_at", "ends_at", RangeBoundary()), RangeOperators.OVERLAPS),
                ],
                condition=Q(starts_at__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.interview_id}"
