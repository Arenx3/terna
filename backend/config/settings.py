"""Django settings for Terna.

Everything comes from the environment (see ``config.env``). The defaults are
safe for local development; ``compose.yaml`` wires the generated secrets.
"""

from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from celery.schedules import crontab
from kombu import Queue

from config.env import env, env_bool, env_int, env_list

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:8080")

# nginx always sets X-Forwarded-Proto, overwriting whatever the client sent.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "core",
    "tenancy",
    "accounts",
    "jobs",
    "events",
    "candidates",
    "messaging",
    "screening",
    "answers",
    "interviews",
    "scorecards",
    "shortlists",
    "analytics",
    "privacy",
    "demo",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # API messages follow the Accept-Language header the app sends.
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
]

AUTH_USER_MODEL = "accounts.User"

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    },
]

# Database

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env_int("POSTGRES_PORT", 5432),
        "NAME": env("POSTGRES_DB", "terna"),
        "USER": env("POSTGRES_USER", "terna"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "CONN_HEALTH_CHECKS": True,
        # Each request is one transaction: the active company (SET LOCAL) lives exactly that long.
        "ATOMIC_REQUESTS": True,
        "OPTIONS": {"connect_timeout": 3},
    }
}

# The unprivileged role the app and workers connect as. Row-level security applies
# to it; only the migration role (POSTGRES_USER of the bootstrap service) bypasses it.
DATABASE_APP_ROLE = env("POSTGRES_APP_USER", "terna_app")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Redis: one logical database per use, so a cache flush never drops queued tasks.

REDIS_HOST = env("REDIS_HOST", "localhost")
REDIS_PORT = env_int("REDIS_PORT", 6379)
REDIS_PASSWORD = env("REDIS_PASSWORD", "")


def redis_url(db: int) -> str:
    auth = f":{quote(REDIS_PASSWORD, safe='')}@" if REDIS_PASSWORD else ""
    return f"redis://{auth}{REDIS_HOST}:{REDIS_PORT}/{db}"


REDIS_DB_BROKER = 0
REDIS_DB_CHANNELS = 1
REDIS_DB_CACHE = 2

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": redis_url(REDIS_DB_CACHE),
    }
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [redis_url(REDIS_DB_CHANNELS)]},
    }
}

# API

REST_FRAMEWORK = {
    # Closed by default: every endpoint must opt out explicitly.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.exceptions.exception_handler",
    "UNAUTHENTICATED_USER": None,
    # Per client IP (IPRateThrottle) and per target address (EmailRateThrottle).
    "DEFAULT_THROTTLE_RATES": {
        # Overridable so end-to-end runs, which sign up repeatedly, are not throttled.
        "signup": env("AUTH_SIGNUP_RATE", "5/hour"),
        "login": "20/min",
        "login_email": "5/min",
        # Every page load restores the session; overridable for fast end-to-end runs.
        "refresh": env("AUTH_REFRESH_RATE", "60/min"),
        "verify_email": "30/hour",
        "resend_verification": "10/hour",
        "resend_verification_email": "3/hour",
        "password_reset": "10/hour",
        "password_reset_email": "3/hour",
        "password_reset_confirm": "20/hour",
        "invite": "50/hour",
        "invitation": "60/hour",
        # Public careers pages, per visitor IP.
        "careers": "120/min",
        # Résumé uploads and applications, per visitor IP. Overridable for end-to-end runs.
        "apply": env("APPLY_RATE", "20/hour"),
        # Emailing someone the link to their portal, per visitor IP.
        "portal_link": env("PORTAL_LINK_RATE", "10/hour"),
        # Data requests from a portal, per visitor IP.
        "data_request": env("DATA_REQUEST_RATE", "10/hour"),
        # Searching answers, per person: each new text asks the ml worker once.
        "answers_search": "120/min",
    },
}

# Authentication

SIMPLE_JWT = {
    # Short-lived and kept in memory by the app; carries the active company.
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10),
    # In an httpOnly cookie, single use: every refresh rotates it.
    "REFRESH_TOKEN_LIFETIME": timedelta(days=14),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}
AUTH_REFRESH_COOKIE = "terna_refresh"
AUTH_REFRESH_COOKIE_PATH = "/api/auth/"
# Set to true behind HTTPS. Plain HTTP on localhost needs it off.
AUTH_COOKIE_SECURE = env_bool("AUTH_COOKIE_SECURE", False)

EMAIL_VERIFICATION_MAX_AGE = int(timedelta(days=3).total_seconds())
PASSWORD_RESET_TIMEOUT = int(timedelta(hours=2).total_seconds())

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Base URL of the web app, used in links sent by email.
PUBLIC_APP_URL = env("PUBLIC_APP_URL", "http://localhost:8080")

SPECTACULAR_SETTINGS = {
    "TITLE": "Terna API",
    "DESCRIPTION": "Applicant tracking with explainable screening and async video interviews.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Separate request and response shapes, so clients never have to send read-only fields.
    "COMPONENT_SPLIT_REQUEST": True,
    # Swagger UI assets are bundled, so the docs work offline.
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    # Two fields are called "status"; name their enums explicitly.
    "ENUM_NAME_OVERRIDES": {
        "HealthStatusEnum": "core.serializers.STATUS_CHOICES",
        "InvitationStatusEnum": "accounts.serializers.INVITATION_STATUSES",
        "JobStatusEnum": "jobs.models.Job.Status",
        "RequirementKindEnum": "jobs.models.Requirement.Kind",
        "StageKindEnum": "jobs.models.StageKind",
        "EventTypeEnum": "events.models.EventType",
        "SalaryPeriodEnum": "jobs.models.Job.SalaryPeriod",
        "RejectionReasonEnum": "candidates.models.Application.RejectionReason",
        "DataRequestKindEnum": "privacy.models.DataRequest.Kind",
        "DataRequestStatusEnum": "privacy.models.DataRequest.Status",
        "TemplateKindEnum": "messaging.models.TemplateKind",
        "EmailStatusEnum": "messaging.models.EmailMessage.Status",
        "ExtractionStatusEnum": "screening.models.ResumeExtraction.Status",
        "ExtractionReasonEnum": "screening.models.ResumeExtraction.Reason",
        # Recordings and transcripts move through the same states.
        "ProcessingStatusEnum": "answers.models.Transcript.Status",
        "SectionEnum": "screening.models.Section",
        "RedactionKindEnum": "screening.redaction.HIDDEN_KINDS",
        "ScreeningStatusEnum": "screening.models.Screening.Status",
        "VerdictEnum": "screening.models.Verdict",
        "SignalLevelEnum": "screening.serializers.SIGNAL_LEVELS",
        "SignalEnum": "screening.serializers.SIGNALS",
        "AnswerFormatEnum": "jobs.models.AnswerFormat",
        "AnswersStatusEnum": "answers.models.AnswerRequest.Status",
        "RecordingFormatEnum": "answers.views.RECORDING_FORMATS",
    },
}

# Celery: each worker consumes one queue, so a long transcription never delays an email.

CELERY_BROKER_URL = redis_url(REDIS_DB_BROKER)
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_QUEUES = (Queue("default"), Queue("media"), Queue("ml"))
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TASK_IGNORE_RESULT = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_ROUTES = {
    "screening.tasks.extract_resume": {"queue": "ml"},
    "screening.tasks.screen_application": {"queue": "ml"},
    "screening.tasks.load_model": {"queue": "ml"},
    "answers.tasks.process_recording": {"queue": "media"},
    "answers.tasks.transcribe_answer": {"queue": "ml"},
    "answers.tasks.load_transcription_model": {"queue": "ml"},
    "answers.tasks.embed_transcript": {"queue": "ml"},
    "answers.tasks.embed_query": {"queue": "ml"},
    # Demo recordings are made with FFmpeg, which only the media worker has.
    "demo.tasks.render_recording": {"queue": "media"},
}
CELERY_BEAT_SCHEDULER = "core.beat:HeartbeatScheduler"
CELERY_BEAT_MAX_LOOP_INTERVAL = 30
CELERY_BEAT_SCHEDULE: dict = {
    # Safety net for the transactional outbox: events whose kick was lost still go out.
    "dispatch-outbox": {"task": "events.tasks.dispatch_outbox", "schedule": 30.0},
    # Résumés uploaded for applications that were never sent.
    "purge-incoming-uploads": {
        "task": "candidates.tasks.purge_incoming_uploads",
        "schedule": 3600.0,
    },
    # Recording uploads cut short and never resumed: their parts go within the day.
    "abort-stale-recording-uploads": {
        "task": "answers.tasks.abort_stale_recording_uploads",
        "schedule": 3600.0,
    },
    # Recordings never processed (a lost kick) or whose worker died go again.
    "recover-recordings": {"task": "answers.tasks.recover_recordings", "schedule": 300.0},
    # Transcriptions never run (a lost kick) or whose worker died go again.
    "recover-transcripts": {"task": "answers.tasks.recover_transcripts", "schedule": 300.0},
    "remind-interviews": {"task": "interviews.tasks.remind_interviews", "schedule": 600.0},
    "remind-scorecards": {"task": "scorecards.tasks.remind_scorecards", "schedule": 600.0},
    "alert-waiting": {"task": "analytics.tasks.alert_waiting", "schedule": 3600.0},
    # Daily, at night (UTC 08:00 is 02:00 in Mexico City).
    "watch-data-requests": {"task": "privacy.tasks.watch_requests", "schedule": 3600.0},
    "purge-expired": {"task": "privacy.tasks.purge_expired", "schedule": crontab(hour=8, minute=0)},
    # Résumés that were never read (or whose worker died) are read again.
    "recover-resume-extractions": {
        "task": "screening.tasks.recover_resume_extractions",
        "schedule": 120.0,
    },
    # Applications never screened, or screened by older rules, are screened again.
    "recover-screenings": {"task": "screening.tasks.recover_screenings", "schedule": 120.0},
}

# Screening: a local multilingual sentence model, downloaded once into the ml worker's
# cache. The revision pins the exact weights, so a screening never changes by itself.
EMBEDDING_MODEL = env(
    "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)
EMBEDDING_MODEL_REVISION = env(
    "EMBEDDING_MODEL_REVISION", "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
)
ML_THREADS = env_int("ML_THREADS", 2)

# Transcription: Whisper (faster-whisper, int8) on the ml worker's CPU, downloaded once.
# `small` by default (2 minutes of speech in 70 to 100 s on 4 threads); CI uses `tiny`. A
# size name or a Hugging Face repository. Known sizes are pinned, like the embeddings.
WHISPER_REVISIONS = {
    "tiny": "d90ca5fe260221311c53c58e660288d3deb8d356",
    "base": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
    "small": "536b0662742c02347bc0e980a01041f333bce120",
}
TRANSCRIPTION_MODEL = env("TRANSCRIPTION_MODEL", "small")
TRANSCRIPTION_MODEL_REVISION = env(
    "TRANSCRIPTION_MODEL_REVISION", WHISPER_REVISIONS.get(TRANSCRIPTION_MODEL, "")
)
TRANSCRIPTION_COMPUTE_TYPE = env("TRANSCRIPTION_COMPUTE_TYPE", "int8")
# Greedy decoding: about as accurate as a beam of 5 for answers like these, and much faster.
TRANSCRIPTION_BEAM_SIZE = env_int("TRANSCRIPTION_BEAM_SIZE", 1)
# The ml worker runs one task at a time, at low priority: a transcription can use more
# cores than the embeddings without slowing the API down.
TRANSCRIPTION_THREADS = env_int("TRANSCRIPTION_THREADS", 4)

# Object storage (S3 compatible). The public endpoint is the one browsers reach.

STORAGE_ENDPOINT_URL = env("STORAGE_ENDPOINT_URL", "http://localhost:9000")
STORAGE_PUBLIC_URL = env("STORAGE_PUBLIC_URL", STORAGE_ENDPOINT_URL)
STORAGE_BUCKET = env("STORAGE_BUCKET", "terna")
STORAGE_REGION = env("STORAGE_REGION", "us-east-1")
STORAGE_ACCESS_KEY = env("STORAGE_ACCESS_KEY")
STORAGE_SECRET_KEY = env("STORAGE_SECRET_KEY")
# Browsers upload résumés straight to storage from these origins (bucket CORS).
STORAGE_CORS_ORIGINS = [
    *env_list("STORAGE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"),
    PUBLIC_APP_URL.rstrip("/"),
]

# Email: Mailpit catches everything locally; point these at a real provider to send for real.

EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 1025)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", False)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Terna <no-reply@terna.localhost>")

# Internationalization

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("es", "Español")]
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}
