from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from candidates.models import Application
from jobs.models import AnswerFormat, Question
from tenancy.models import TenantModel


class AnswerRequest(TenantModel):
    """A candidate's invitation to answer the job's questions, through a private link.

    The link carries a random token; only its hash is stored. Inviting again sends
    a new link and keeps what was already answered.
    """

    class Status(models.TextChoices):
        INVITED = "invited", _("Invited")
        STARTED = "started", _("Started")
        SUBMITTED = "submitted", _("Submitted")

    application = models.OneToOneField(
        Application,
        on_delete=models.CASCADE,
        related_name="answer_request",
        verbose_name=_("application"),
    )
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.INVITED
    )
    invited_at = models.DateTimeField(_("invited at"), default=timezone.now)
    invited_by_name = models.CharField(_("invited by"), max_length=150, blank=True)
    expires_at = models.DateTimeField(_("expires at"))
    started_at = models.DateTimeField(_("started at"), null=True, blank=True)
    submitted_at = models.DateTimeField(_("submitted at"), null=True, blank=True)
    # Recordings started, by question id. A take counts when it starts, so reloading
    # the page doesn't give one back.
    takes = models.JSONField(_("takes"), default=dict, blank=True)

    class Meta:
        verbose_name = _("answer request")
        verbose_name_plural = _("answer requests")

    def __str__(self) -> str:
        return f"{self.application_id} ({self.status})"

    @property
    def expired(self) -> bool:
        return self.status != self.Status.SUBMITTED and self.expires_at <= timezone.now()


class Answer(TenantModel):
    """One answer to one question, in the format the candidate chose."""

    class MediaStatus(models.TextChoices):
        """What the `media` worker has made of a recording (nothing, for text)."""

        NONE = "", _("none")
        PENDING = "pending", _("pending")
        PROCESSING = "processing", _("processing")
        READY = "ready", _("ready")
        FAILED = "failed", _("failed")

    class MediaReason(models.TextChoices):
        UNREADABLE = "unreadable", _("unreadable")
        NO_VIDEO = "no_video", _("no video")
        NO_AUDIO = "no_audio", _("no audio")
        TOO_LONG = "too_long", _("too long")
        TIMEOUT = "timeout", _("timeout")
        STORAGE = "storage", _("storage")
        ERROR = "error", _("error")

    request = models.ForeignKey(
        AnswerRequest, on_delete=models.CASCADE, related_name="answers", verbose_name=_("request")
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
        verbose_name=_("question"),
    )
    # The question as the candidate read it, in case the job changes it later.
    question_text = models.CharField(_("question"), max_length=500)
    format = models.CharField(_("format"), max_length=5, choices=AnswerFormat.choices)
    text = models.TextField(_("text"), blank=True, max_length=5000)
    # A recording: where it is in storage, what it is, how long (as the browser timed it).
    storage_key = models.CharField(_("storage key"), max_length=300, blank=True)
    content_type = models.CharField(_("content type"), max_length=40, blank=True)
    size = models.PositiveBigIntegerField(_("size"), default=0)
    duration_seconds = models.PositiveSmallIntegerField(_("duration"), default=0)
    # Processing: HLS and a thumbnail for video, AAC for voice, 16 kHz audio for both.
    # Once ready, the duration is the file's, not the browser's.
    media_status = models.CharField(
        _("media status"),
        max_length=10,
        choices=MediaStatus.choices,
        default=MediaStatus.PENDING,
        blank=True,
    )
    media_reason = models.CharField(
        _("media failure reason"), max_length=20, choices=MediaReason.choices, blank=True
    )
    media_detail = models.CharField(_("media failure detail"), max_length=500, blank=True)
    media_attempts = models.PositiveSmallIntegerField(_("processing attempts"), default=0)
    media_started_at = models.DateTimeField(_("processing started at"), null=True, blank=True)
    # The HLS sizes made, as [{"width": 640, "height": 360}, ...].
    media_renditions = models.JSONField(_("renditions"), default=list, blank=True)
    processed_at = models.DateTimeField(_("processed at"), null=True, blank=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("answer")
        verbose_name_plural = _("answers")
        constraints = [  # noqa: RUF012 (Django API)
            models.UniqueConstraint(fields=["request", "question"], name="answers_answer_once"),
        ]

    def __str__(self) -> str:
        return f"{self.request_id}: {self.format}"
