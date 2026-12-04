"""The demo's hiring journey at Acme Industrial, so every screen has something true
to show: answers with recordings and transcripts, interviews held and coming,
scorecards (with one interviewer a point below the panel), a terna shared with
the hiring manager, six months of history for analytics, people waiting on the
team, purges coming up and an open data request.

Everyone and everything here is made up: names under example.com, employers and
schools that don't exist, a synthetic voice over a test pattern. History is
written as the events it would have produced, dated when it would have happened,
so the audit log, the board and analytics all tell the same story.
"""

import hashlib
import random
import unicodedata
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from answers.models import Answer, AnswerRequest, Clip
from candidates.models import Application, Candidate, Comment, ConsentRecord, Resume
from candidates.services import PRIVACY_NOTICE_VERSION
from core.storage import s3_client
from demo.resumes import resume_pdf
from events.models import EventType, OutboxEvent
from events.outbox import emit
from interviews.models import Interview, PanelSeat, Schedule
from jobs.models import Job, PipelineStage, Question, StageKind
from messaging.models import EmailMessage, TemplateKind
from privacy import requests as data_requests
from privacy import retention
from privacy.models import DataRequest
from scorecards.models import Competency, Scorecard
from shortlists import services as shortlists

DAY = timedelta(days=1)

# Weekday mornings and afternoons, Mexico City time.
OFFICE_HOURS = [
    {"weekday": day, "start": start, "end": end}
    for day in range(5)
    for start, end in (("09:00", "13:00"), ("15:00", "18:00"))
]

COMPETENCIES = (
    ("Diseño de APIs", "Contratos claros, versionado, errores útiles, paginación."),
    ("Operación en producción", "Observabilidad, incidentes, Kubernetes, despliegues seguros."),
    ("Comunicación", "Explica decisiones técnicas a quien no es técnico."),
)

# Each finalist's level per competency: Ana and Luis score it; Diego, a point lower.
PANEL = {
    "Mateo Rivera": (4, 4, 3, "strong_yes"),
    "Valentina Cruz": (4, 3, 4, "yes"),
    "Andrés Molina": (3, 4, 3, "yes"),
    "Renata Salas": (2, 3, 3, "no"),
    "Iker Domínguez": (3, 2, 2, "no"),
    "Paula Navarro": (3, 3, 4, "yes"),
}

JUSTIFICATIONS = {
    4: "Lo mostró con un ejemplo propio y concreto, y respondió bien a las repreguntas.",
    3: "Lo sabe aplicar; le faltó profundidad en los casos límite que le planteamos.",
    2: "Respuestas generales; no pudo bajar a un caso real cuando se lo pedimos.",
    1: "No lo demostró en la entrevista.",
}

MORE_APPLICANTS = (
    (
        "Renata Salas",
        (
            "Renata Salas",
            "Backend Developer · Puebla, Pue. · renata.salas@example.com",
            "# Experience",
            "Backend Developer, Servicios Digitales del Sur (2020 – Present)",
            "• REST APIs in Python and Flask for a billing product.",
            "• PostgreSQL schemas and migrations for six services.",
            "# Skills",
            "Python, Flask, PostgreSQL, Docker",
        ),
    ),
    (
        "Iker Domínguez",
        (
            "Iker Domínguez",
            "Software Engineer · Mérida, Yuc. · iker.dominguez@example.com",
            "# Experience",
            "Software Engineer, Plataformas Peninsulares (2019 – Present)",
            "• Node.js and Python services; Kubernetes for staging environments.",
            "# Skills",
            "Node.js, Python, Kubernetes, MongoDB",
        ),
    ),
    (
        "Paula Navarro",
        (
            "Paula Navarro",
            "Backend Engineer · León, Gto. · paula.navarro@example.com",
            "# Experience",
            "Backend Engineer, Comercio Bajío (2018 – Present)",
            "• Python APIs for 1M customers; Kubernetes in production since 2021.",
            "• PostgreSQL tuning: partitioned the orders table, cut reports from minutes to seconds.",
            "• Mentored two interns into full-time engineers.",
            "# Languages",
            "Spanish (native), English (B2)",
        ),
    ),
    (
        "Fernanda Ruiz",
        (
            "Fernanda Ruiz",
            "Backend Engineer · Toluca, Méx. · fernanda.ruiz@example.com",
            "# Experience",
            "Backend Engineer, Transportes del Altiplano (2020 – Present)",
            "• Python and Django for fleet tracking; RabbitMQ for events.",
            "# Skills",
            "Python, Django, RabbitMQ, PostgreSQL",
        ),
    ),
    (
        "Tomás Herrera",
        (
            "Tomás Herrera",
            "Platform Engineer · Saltillo, Coah. · tomas.herrera@example.com",
            "# Experience",
            "Platform Engineer, Manufactura del Noreste (2017 – Present)",
            "• Kubernetes clusters for 30 services; Python tooling for releases.",
            "# Skills",
            "Kubernetes, Terraform, Python, Go",
        ),
    ),
)

BLIND_APPLICANTS = (
    (
        "Lorena Vidal",
        (
            "Lorena Vidal",
            "Diseñadora UX · Monterrey, NL · lorena.vidal@example.com",
            "# Experiencia",
            "Diseñadora UX, Software para Talleres (2021 – actual)",
            "• Investigación con usuarios en planta; 25 pruebas de usabilidad.",
            "• Prototipos en Figma para la app de mantenimiento.",
            "# Habilidades",
            "Figma, investigación con usuarios, prototipado",
        ),
    ),
    (
        "Emilio Ochoa",
        (
            "Emilio Ochoa",
            "Diseñador de producto · Puebla, Pue. · emilio.ochoa@example.com",
            "# Experiencia",
            "Diseñador de producto, Agencia Centro (2019 – actual)",
            "• Productos SaaS publicados para logística y retail.",
            "• Sistema de diseño compartido por tres equipos.",
            "# Habilidades",
            "Figma, sistemas de diseño, HTML y CSS",
        ),
    ),
)

# For six months of history: plain, made-up names.
FIRST_NAMES = (
    "Adriana", "Bruno", "Carla", "Daniel", "Elena", "Fabián", "Gabriela", "Héctor",
    "Irene", "Jaime", "Karla", "Leonel", "Mónica", "Nicolás", "Olga", "Pablo",
    "Rocío", "Sergio", "Tania", "Ulises", "Verónica", "Xavier", "Yolanda", "Zoe",
)  # fmt: skip
LAST_NAMES = (
    "Aguirre", "Barrios", "Cárdenas", "Delgado", "Escobar", "Fuentes", "Gallardo",
    "Ibarra", "Juárez", "Lozano", "Montes", "Nava", "Orozco", "Pineda", "Quiroga",
)  # fmt: skip
SOURCES = (
    ("linkedin", 0.55), ("careers", 0.45), ("occ", 0.35), ("referral", 0.8),
    ("indeed", 0.3), ("computrabajo", 0.3),
)  # fmt: skip


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


class Clock:
    """Writes events as if they happened then."""

    def emit(self, at: datetime, type_, **kwargs) -> OutboxEvent:
        event = emit(type_, **kwargs)
        OutboxEvent.objects.filter(pk=event.pk).update(occurred_at=at)
        return event


clock = Clock()


def _stage(job: Job, kind: str) -> PipelineStage:
    return PipelineStage.objects.filter(job=job, kind=kind).order_by("position").first()


def _describe(stage: PipelineStage) -> dict:
    return {"id": stage.id, "kind": stage.kind, "name": stage.name}


def _candidate_actor(application: Application) -> SimpleNamespace:
    return SimpleNamespace(id=None, full_name=application.candidate.full_name)


def apply(job: Job, name: str, lines, at: datetime, source: str = "careers") -> Application:
    """An application as the careers page would have made it, dated `at`."""
    email = f"{_ascii(name).replace(' ', '.')}@example.com"
    candidate, _ = Candidate.objects.get_or_create(
        email=email, defaults={"full_name": name, "language": "es"}
    )
    resume = None
    if lines:
        content = resume_pdf(list(lines))
        key = f"resumes/{job.company_id}/{uuid.uuid4()}.pdf"
        s3_client().put_object(
            Bucket=settings.STORAGE_BUCKET, Key=key, Body=content, ContentType="application/pdf"
        )
        resume = Resume.objects.create(
            candidate=candidate,
            storage_key=key,
            filename=f"CV {name}.pdf",
            format=Resume.Format.PDF,
            size=len(content),
        )
    first = job.stages.order_by("position").first()
    application = Application.objects.create(
        job=job, candidate=candidate, stage=first, resume=resume, source=source
    )
    Application.objects.filter(pk=application.pk).update(created_at=at, stage_entered_at=at)
    application.refresh_from_db()
    ConsentRecord.objects.create(
        candidate=candidate,
        application=application,
        notice_version=PRIVACY_NOTICE_VERSION,
        purpose=ConsentRecord.Purpose.RECRUITMENT,
        accepted_at=at,
        user_agent="Terna demo seed",
    )
    clock.emit(
        at,
        EventType.APPLICATION_SUBMITTED,
        entity_type="application",
        entity_id=application.id,
        label=job.title,
        payload={"job_id": str(job.id), "source": source, "stage": _describe(first)},
        actor=_candidate_actor(application),
    )
    return application


def backdate(application: Application, at: datetime) -> None:
    """An application the base seed made today: as if it came in at `at`."""
    Application.objects.filter(pk=application.pk).update(created_at=at, stage_entered_at=at)
    ConsentRecord.objects.filter(application=application).update(accepted_at=at)
    OutboxEvent.objects.filter(
        entity_type="application",
        entity_id=str(application.pk),
        type=EventType.APPLICATION_SUBMITTED,
        status=OutboxEvent.Status.PENDING,
    ).update(occurred_at=at)
    application.refresh_from_db()


def move(application: Application, kind: str, at: datetime, actor: User, reason: str = ""):
    application.refresh_from_db()
    previous = application.stage
    target = _stage(application.job, kind)
    rejecting = kind == StageKind.REJECTED
    Application.objects.filter(pk=application.pk).update(
        stage=target,
        stage_entered_at=at,
        rejection_reason=reason if rejecting else "",
    )
    clock.emit(
        at,
        EventType.APPLICATION_STAGE_CHANGED,
        entity_type="application",
        entity_id=application.id,
        label=application.candidate.full_name,
        payload={
            "job_id": str(application.job_id),
            "job_title": application.job.title,
            "from": _describe(previous),
            "to": _describe(target),
            "reason": reason if rejecting else "",
        },
        actor=actor,
    )
    application.refresh_from_db()
    return application


def answer(
    application: Application,
    invited: datetime,
    sent: datetime | None,
    replies: list[tuple[Question, str, str]],
    actor: User,
) -> list[Answer]:
    """Invited to answer at `invited`; sent at `sent` (or still to do). Each reply:
    (question, format, text); recordings get their file from the media worker."""
    token = uuid.uuid4().hex
    request = AnswerRequest.objects.create(
        application=application,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        invited_at=invited,
        invited_by_name=actor.full_name,
        expires_at=invited + 7 * DAY,
        status=AnswerRequest.Status.SUBMITTED if sent else AnswerRequest.Status.INVITED,
        submitted_at=sent,
    )
    clock.emit(
        invited,
        EventType.ANSWERS_INVITED,
        entity_type="application",
        entity_id=application.id,
        label=application.candidate.full_name,
        payload={"job_id": str(application.job_id), "expires_at": invited + 7 * DAY},
        actor=actor,
    )
    made = []
    for question, answer_format, text in replies:
        recording = answer_format != "text"
        made.append(
            Answer.objects.create(
                request=request,
                question=question,
                question_text=question.text,
                format=answer_format,
                text="" if recording else text,
                storage_key=(
                    f"answers/{application.company_id}/{uuid.uuid4()}.webm" if recording else ""
                ),
                duration_seconds=21 if recording else 0,
                # The media worker makes the file first, then marks it pending.
                media_status=Answer.MediaStatus.NONE,
            )
        )
    if sent:
        clock.emit(
            sent,
            EventType.ANSWERS_SUBMITTED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={"job_id": str(application.job_id), "answers": len(made)},
            actor=_candidate_actor(application),
        )
    return made


def interview(
    application: Application,
    title: str,
    starts: datetime,
    panel: list[User],
    *,
    minutes: int = 60,
    booked: datetime | None = None,
    status: str = Interview.Status.SCHEDULED,
) -> Interview:
    ends = starts + timedelta(minutes=minutes)
    held = ends < timezone.now()
    row = Interview.objects.create(
        application=application,
        title=title,
        duration_minutes=minutes,
        mode=Interview.Mode.VIDEO,
        location="https://meet.example/terna-demo",
        window_starts_at=starts - 3 * DAY,
        window_ends_at=starts + 4 * DAY,
        status=status,
        starts_at=starts if status == Interview.Status.SCHEDULED else None,
        ends_at=ends if status == Interview.Status.SCHEDULED else None,
        candidate_timezone="America/Mexico_City",
        created_by=panel[0],
        scorecards_reminded_at=timezone.now() if held else None,
    )
    for person in panel:
        PanelSeat.objects.create(
            interview=row,
            user=person,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
        )
    if status == Interview.Status.SCHEDULED and booked:
        clock.emit(
            booked,
            EventType.INTERVIEW_SCHEDULED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={
                "job_id": str(application.job_id),
                "interview_id": str(row.id),
                "title": title,
                "starts_at": starts,
            },
            actor=_candidate_actor(application),
        )
    return row


def scorecard(row: Interview, person: User, levels, recommendation: str, offset: int = 0):
    competencies = list(Competency.objects.filter(job=row.application.job).order_by("position"))
    ratings = []
    for competency, level in zip(competencies, levels, strict=True):
        score = max(1, min(4, level + offset))
        ratings.append(
            {
                "competency": competency.id,
                "name": competency.name,
                "score": score,
                "justification": JUSTIFICATIONS[score],
            }
        )
    sent = row.ends_at + timedelta(hours=3)
    Scorecard.objects.create(
        interview=row,
        interviewer=person,
        interviewer_name=person.full_name,
        status=Scorecard.Status.SUBMITTED,
        recommendation=recommendation,
        summary="Buen candidato para el equipo." if recommendation.endswith("yes") else "",
        ratings=ratings,
        submitted_at=sent,
    )
    clock.emit(
        sent,
        EventType.SCORECARD_SUBMITTED,
        entity_type="application",
        entity_id=row.application_id,
        label=row.application.candidate.full_name,
        payload={
            "interview_id": str(row.id),
            "title": row.title,
            "job_id": str(row.application.job_id),
        },
        actor=person,
    )


def seed_journey(team: dict[str, User]) -> list[str]:
    """Runs inside Acme's tenant context. Only once: an interview means it's done."""
    if Interview.objects.exists():
        return []
    now = timezone.now()
    ana, luis, marta, diego = (team[k] for k in ("ana", "luis", "marta", "diego"))
    for person in (ana, luis, marta, diego):
        Schedule.objects.get_or_create(
            user=person, defaults={"timezone": "America/Mexico_City", "weekly": OFFICE_HOURS}
        )

    with transaction.atomic():
        _backend_journey(now, ana, luis, marta, diego)
        _blind_job(now, luis)
        _history(now, luis)
        _data_request(now)
    retention.announce(now)
    return ["Acme Industrial: added the hiring journey and six months of history."]


def _backend_journey(now, ana, luis, marta, diego) -> None:
    job = Job.objects.get(title="Senior Backend Engineer")
    for position, (name, guidance) in enumerate(COMPETENCIES):
        Competency.objects.get_or_create(
            job=job, name=name, defaults={"guidance": guidance, "position": position}
        )
    q1, q2 = list(Question.objects.filter(job=job).order_by("position"))

    people = {a.candidate.full_name: a for a in Application.objects.filter(job=job)}
    for days, name in (
        (30, "Mateo Rivera"),
        (28, "Valentina Cruz"),
        (27, "Camila Ortega"),
        (26, "Andrés Molina"),
    ):
        backdate(people[name], now - days * DAY)
    for (name, lines), days, source in zip(
        MORE_APPLICANTS,
        (25, 24, 22, 9, 8),
        ("linkedin", "occ", "referral", "careers", "linkedin"),
        strict=True,
    ):
        people[name] = apply(job, name, lines, now - days * DAY, source)

    # Screening, then the questions: two answered aloud, the rest in writing.
    replies = {
        "Mateo Rivera": [(q1, "video", ""), (q2, "text", "Separaría primero la lectura de catálogos detrás de una caché y mediría p95 antes y después.")],
        "Valentina Cruz": [(q1, "audio", ""), (q2, "text", "Empezaría por el endpoint más lento, extraería su lógica a un servicio con su propia base y un contrato versionado.")],
        "Andrés Molina": [(q1, "text", "Lideré un incidente de certificados vencidos en el ingress: agregamos alertas a 30 días y rotación automática."), (q2, "text", "Con un patrón strangler: un proxy delante del monolito que envía cada ruta al servicio nuevo cuando está listo.")],
        "Renata Salas": [(q1, "text", "Un despliegue con una migración que bloqueaba la tabla de pagos; ahora las probamos con datos de producción anonimizados."), (q2, "text", "Separaría por dominio de negocio y movería primero lo que menos cambia.")],
        "Iker Domínguez": [(q1, "text", "Una caída de MongoDB por falta de índices. Agregamos índices y monitoreo."), (q2, "text", "Con microservicios desde el inicio.")],
        "Paula Navarro": [(q1, "text", "Una consulta de reportes tiró la base de pedidos un lunes; particionamos la tabla y movimos reportes a una réplica."), (q2, "text", "Midiendo primero, y extrayendo el endpoint detrás de una bandera para regresar rápido si algo falla.")],
    }  # fmt: skip
    recordings = []
    for index, (name, answers) in enumerate(replies.items()):
        application = people[name]
        start = application.created_at
        move(application, StageKind.SCREENING, start + 2 * DAY, luis)
        made = answer(
            application, start + 2 * DAY + timedelta(hours=1), start + 4 * DAY, answers, luis
        )
        for row in made:
            if row.format != "text":
                recordings.append((row, "en" if index == 0 else "es", row.format == "video"))
        move(application, StageKind.INTERVIEW, start + 9 * DAY, luis)

    # Camila: not a fit; told so, kindly.
    camila = move(people["Camila Ortega"], StageKind.REJECTED, now - 20 * DAY, luis, "requirements")
    EmailMessage.objects.create(
        application=camila,
        kind=TemplateKind.REJECTION,
        language="es",
        to=camila.candidate.email,
        subject="Sobre tu postulación a Senior Backend Engineer",
        body=(
            "Hola, Camila:\n\nGracias por tu interés y por el tiempo que le dedicaste al proceso. "
            "Esta vez seguiremos con otros perfiles.\n\nTe deseamos lo mejor.\n\nAcme Industrial"
        ),
        status=EmailMessage.Status.SENT,
        sent_at=now - 20 * DAY,
        created_by_name=luis.full_name,
    )

    # The technical interview, held, with the panel's scorecards: Diego a point lower.
    for offset, (name, (api, ops, talk, recommendation)) in enumerate(PANEL.items()):
        application = people[name]
        starts = (now - (15 - offset) * DAY).replace(hour=17, minute=0, second=0, microsecond=0)
        row = interview(
            application, "Entrevista técnica", starts, [ana, luis, diego], booked=starts - 3 * DAY
        )
        for person in (ana, luis):
            scorecard(row, person, (api, ops, talk), recommendation)
        scorecard(
            row, diego, (api, ops, talk), "no" if recommendation == "yes" else recommendation, -1
        )
    move(people["Renata Salas"], StageKind.REJECTED, now - 8 * DAY, luis, "requirements")
    move(people["Iker Domínguez"], StageKind.REJECTED, now - 7 * DAY, luis, "requirements")

    # Coming up: Valentina meets the hiring manager; Paula still has to pick a time.
    soon = (now + 3 * DAY).replace(hour=16, minute=0, second=0, microsecond=0)
    interview(
        people["Valentina Cruz"],
        "Conversación con Marta",
        soon,
        [marta],
        minutes=45,
        booked=now - DAY,
    )
    interview(
        people["Paula Navarro"],
        "Conversación con Marta",
        now + 2 * DAY,
        [marta],
        minutes=45,
        status=Interview.Status.AWAITING,
    )

    # Talk among the team.
    Comment.objects.create(
        application=people["Mateo Rivera"],
        author=luis,
        author_name=luis.full_name,
        body="Su respuesta en video sobre el incidente de Kubernetes es lo mejor que hemos visto. Marta, échale un ojo.",
        mentions=[marta.id],
    )
    Comment.objects.create(
        application=people["Andrés Molina"],
        author=diego,
        author_name=diego.full_name,
        body="Muy sólido en operación; en diseño de APIs le faltó profundidad.",
    )

    # The recordings: made by the media worker, then processed and transcribed.
    from demo.tasks import render_recording

    company_id = str(job.company_id)
    for row, language, video in recordings:
        transaction.on_commit(
            lambda row=row, language=language, video=video: render_recording.delay(
                company_id, row.id, language, video
            )
        )
    mateo_video = next(row for row, _language, video in recordings if video)
    clip = Clip.objects.create(
        answer=mateo_video,
        storage_key=mateo_video.storage_key,
        start=4.0,
        end=14.0,
        created_by=luis,
        created_by_name=luis.full_name,
        expires_at=now + 30 * DAY,
    )

    # The terna, shared with Marta: she decides.
    shortlist = shortlists.set_finalists(
        job,
        [
            {"application": people["Mateo Rivera"].id, "note": "El más fuerte en producción; su clip lo dice todo.", "clips": [clip.id]},
            {"application": people["Valentina Cruz"].id, "note": "Mejor comunicación del panel; viene de fintech con mucho volumen.", "clips": []},
            {"application": people["Andrés Molina"].id, "note": "Opera Kubernetes a diario; confirmar su interés en diseño de APIs.", "clips": []},
        ],
    )  # fmt: skip
    shortlists.share(shortlist, 7, luis)


def _blind_job(now, luis) -> None:
    job = Job.objects.get(title="Diseñadora o diseñador de producto")
    for (name, lines), days, source in zip(
        BLIND_APPLICANTS, (6, 4), ("linkedin", "referral"), strict=True
    ):
        apply(job, name, lines, now - days * DAY, source)
    sofia = Application.objects.filter(job=job, candidate__full_name="Sofía Herrera").first()
    if sofia:
        backdate(sofia, now - 10 * DAY)
        move(sofia, StageKind.SCREENING, now - 8 * DAY, luis)


def _history(now, luis) -> None:
    """Six months of a closed job, Customer Success lead, from first application to hire."""
    job = Job.objects.get(title="Líder de Customer Success")
    q1, _ = Question.objects.get_or_create(
        job=job, text="Cuéntanos de una cuenta que salvaste de cancelar.", defaults={"formats": ["text", "audio", "video"], "position": 0}
    )  # fmt: skip
    q2, _ = Question.objects.get_or_create(
        job=job, text="¿Cómo medirías la salud de una cartera de clientes?", defaults={"formats": ["text", "video"], "position": 1}
    )  # fmt: skip
    rng = random.Random(2026)
    names = [f"{first} {last}" for first in FIRST_NAMES for last in LAST_NAMES]
    rng.shuffle(names)
    hired = False
    for index in range(38):
        name = names[index]
        source, quality = rng.choice(SOURCES)
        at = now - timedelta(days=rng.uniform(25, 178), hours=rng.uniform(0, 10))
        application = apply(job, name, (), at, source)
        when = at
        reached = StageKind.APPLIED
        for kind, mean in (
            (StageKind.SCREENING, 3),
            (StageKind.INTERVIEW, 6),
            (StageKind.OFFER, 8),
        ):
            if rng.random() > quality + (0.25 if kind == StageKind.SCREENING else 0):
                break
            when = when + timedelta(days=max(0.4, rng.gauss(mean, mean / 3)))
            move(application, kind, when, luis)
            reached = kind
            if kind == StageKind.SCREENING:
                done = rng.random() < 0.75
                answer(
                    application,
                    when + timedelta(hours=2),
                    when + timedelta(days=rng.uniform(0.5, 3)) if done else None,
                    [(q1, "text", "Detectamos el riesgo a tiempo y armamos un plan con su equipo."), (q2, "text", "Uso, tickets abiertos y avance contra sus objetivos.")] if done else [],
                    luis,
                )  # fmt: skip
        when = when + timedelta(days=rng.uniform(2, 9))
        if reached == StageKind.OFFER and not hired and when < now - 40 * DAY:
            move(application, StageKind.HIRED, when, luis)
            hired = True
        else:
            reason = (
                "withdrew"
                if rng.random() < 0.12
                else (
                    "other_candidate"
                    if reached in (StageKind.INTERVIEW, StageKind.OFFER)
                    else "requirements"
                )
            )
            move(application, StageKind.REJECTED, min(when, now - DAY), luis, reason)  # fmt: skip

    # Two from a year ago: their year is about to end, so they're announced for purging.
    for name in names[38:40]:
        at = now - relativedelta(months=12, days=6)
        application = apply(job, name, (), at, "careers")
        move(application, StageKind.REJECTED, at + DAY, luis, "requirements")


def _data_request(now) -> None:
    """Camila asked for a copy of her data; the deadline is getting close."""
    camila = Candidate.objects.filter(email="camila.ortega@example.com").first()
    if camila is None or DataRequest.objects.exists():
        return
    request = DataRequest.objects.create(
        reference="SOL-0001",
        kind=DataRequest.Kind.ACCESS,
        candidate=camila,
        details="Quiero una copia de todo lo que tienen de mí, incluido lo que dijeron en la entrevista.",
        language="es",
    )
    data_requests.confirm(request, now - 16 * DAY)
