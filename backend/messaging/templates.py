"""Email templates: Terna's defaults, the variables they may use, and a renderer.

The syntax is a deliberately tiny one, `{{ candidate.first_name }}`, filled
from a fixed list of values. It is not Django's template language: a company
admin can't reach anything but those values, and an unknown variable is an
error at save time rather than an empty gap in a candidate's inbox.
"""

import re
from dataclasses import dataclass

from messaging.models import TemplateKind

TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
# Filled by the worker as the email goes out, never before: the candidate's private
# link to their portal stays out of drafts and out of what the team reads.
LATE = ("portal.url",)
BASE_VARIABLES = (
    "candidate.first_name",
    "candidate.full_name",
    "job.title",
    "company.name",
    "portal.url",
)
VARIABLES: dict[str, tuple[str, ...]] = {
    TemplateKind.APPLICATION_RECEIVED: BASE_VARIABLES,
    TemplateKind.STAGE_ADVANCED: (*BASE_VARIABLES, "stage.name"),
    TemplateKind.REJECTION: BASE_VARIABLES,
    TemplateKind.INTERVIEW_INVITATION: (*BASE_VARIABLES, "interview.title"),
    TemplateKind.INTERVIEW_SCHEDULED: (
        *BASE_VARIABLES,
        "interview.title",
        "interview.when",
        "interview.where",
    ),
    TemplateKind.INTERVIEW_REMINDER: (
        *BASE_VARIABLES,
        "interview.title",
        "interview.when",
        "interview.where",
    ),
    TemplateKind.INTERVIEW_CANCELLED: (
        *BASE_VARIABLES,
        "interview.title",
        "interview.when",
        "interview.where",
    ),
    TemplateKind.ANSWERS_INVITATION: (*BASE_VARIABLES, "answers.url", "answers.deadline"),
    # About every application the person has with the company, not one job.
    TemplateKind.PORTAL_LINK: (
        "candidate.first_name",
        "candidate.full_name",
        "company.name",
        "portal.url",
    ),
}

SAMPLE = {
    "es": {
        "candidate.first_name": "Lucía",
        "candidate.full_name": "Lucía Torres",
        "job.title": "Ingeniera o ingeniero backend",
        "company.name": "Acme Industrial",
        "stage.name": "Entrevista",
        "answers.url": "https://terna.example/answers/…",
        "answers.deadline": "2026-12-08",
        "portal.url": "https://terna.example/portal/…",
        "interview.title": "Entrevista técnica",
        "interview.when": "martes 9 de diciembre de 2026, 10:00 (America/Mexico_City)",
        "interview.where": "Videollamada: https://meet.example/abc-defg",
    },
    "en": {
        "candidate.first_name": "Lucía",
        "candidate.full_name": "Lucía Torres",
        "job.title": "Backend Engineer",
        "company.name": "Acme Industrial",
        "stage.name": "Interview",
        "answers.url": "https://terna.example/answers/…",
        "answers.deadline": "2026-12-08",
        "portal.url": "https://terna.example/portal/…",
        "interview.title": "Technical interview",
        "interview.when": "Tuesday, December 9, 2026, 10:00 (America/Mexico_City)",
        "interview.where": "Video call: https://meet.example/abc-defg",
    },
}


@dataclass(frozen=True)
class Text:
    subject: str
    body: str


DEFAULTS: dict[tuple[str, str], Text] = {
    (TemplateKind.APPLICATION_RECEIVED, "es"): Text(
        "Recibimos tu postulación a {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Gracias por postularte a {{ job.title }} en {{ company.name }}. Recibimos tu CV "
        "y el equipo lo revisará con atención.\n\n"
        "Te escribiremos a este correo cuando haya novedades, y puedes ver en qué va "
        "tu proceso cuando quieras:\n\n"
        "{{ portal.url }}\n\n"
        "Tus datos se usan solo para esta vacante, como dice el aviso de privacidad que "
        "aceptaste. Puedes pedir verlos, corregirlos o borrarlos cuando quieras.\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.APPLICATION_RECEIVED, "en"): Text(
        "We received your application for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Thanks for applying to {{ job.title }} at {{ company.name }}. We received your "
        "résumé and the team will review it carefully.\n\n"
        "We'll write to this address when there's news, and you can see where your "
        "application stands at any time:\n\n"
        "{{ portal.url }}\n\n"
        "Your data is used only for this position, as described in the privacy notice you "
        "accepted. You can ask to see, correct or delete it at any time.\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.STAGE_ADVANCED, "es"): Text(
        "Avanzas en el proceso para {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Buenas noticias: tu candidatura a {{ job.title }} pasó a la etapa "
        "«{{ stage.name }}».\n\n"
        "Pronto te contactaremos con los siguientes pasos. Mientras, puedes seguir tu "
        "proceso aquí:\n\n"
        "{{ portal.url }}\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.STAGE_ADVANCED, "en"): Text(
        "You're moving forward for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Good news: your application for {{ job.title }} moved to the "
        "“{{ stage.name }}” stage.\n\n"
        "We'll be in touch soon with the next steps. Meanwhile, you can follow your "
        "application here:\n\n"
        "{{ portal.url }}\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.REJECTION, "es"): Text(
        "Sobre tu postulación a {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Gracias por tu interés en {{ job.title }} y por el tiempo que le dedicaste al "
        "proceso.\n\n"
        "Después de revisar con cuidado todas las candidaturas, decidimos continuar con "
        "otras personas cuyo perfil se ajusta más a lo que el puesto necesita en este "
        "momento. No es un juicio sobre tu valor profesional.\n\n"
        "Nos gustaría tenerte en cuenta para futuras vacantes. Te deseamos mucho éxito.\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.REJECTION, "en"): Text(
        "About your application for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Thank you for your interest in {{ job.title }} and for the time you gave to the "
        "process.\n\n"
        "After carefully reviewing every application, we've decided to move forward with "
        "other candidates whose experience is closer to what the role needs right now. "
        "This isn't a judgment of your professional worth.\n\n"
        "We'd like to keep you in mind for future openings. We wish you every success.\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.INTERVIEW_INVITATION, "es"): Text(
        "Elige el horario de tu entrevista para {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Nos gustó tu perfil para {{ job.title }} y queremos invitarte a una entrevista "
        "({{ interview.title }}). Elige el horario que mejor te acomode:\n\n"
        "{{ portal.url }}\n\n"
        "Si necesitas algún ajuste para la entrevista, avísanos.\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.INTERVIEW_INVITATION, "en"): Text(
        "Pick a time for your interview for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "We liked your profile for {{ job.title }} and would like to invite you to an "
        "interview ({{ interview.title }}). Pick the time that suits you best:\n\n"
        "{{ portal.url }}\n\n"
        "If you need any accommodation for the interview, just let us know.\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.ANSWERS_INVITATION, "es"): Text(
        "Unas preguntas sobre tu postulación a {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Antes de la entrevista queremos escucharte. Preparamos unas preguntas para "
        "{{ job.title }} que puedes responder cuando te acomode, por escrito, con audio o "
        "con video, como prefieras:\n\n"
        "{{ answers.url }}\n\n"
        "El enlace es solo tuyo y funciona hasta el {{ answers.deadline }}. Puedes "
        "prepararte antes de cada respuesta y, si quieres, repetirla.\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.ANSWERS_INVITATION, "en"): Text(
        "A few questions about your application for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Before the interview, we'd like to hear from you. We prepared a few questions "
        "for {{ job.title }} that you can answer whenever it suits you, in writing, audio "
        "or video, whichever you prefer:\n\n"
        "{{ answers.url }}\n\n"
        "The link is yours alone and works until {{ answers.deadline }}. You can prepare "
        "before each answer and, if you like, record it again.\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.PORTAL_LINK, "es"): Text(
        "Tu enlace para seguir tu proceso en {{ company.name }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Aquí está tu enlace para ver en qué va cada una de tus postulaciones en "
        "{{ company.name }}:\n\n"
        "{{ portal.url }}\n\n"
        "Es solo tuyo y funciona durante 30 días. Si no lo pediste, puedes ignorar "
        "este correo.\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.PORTAL_LINK, "en"): Text(
        "Your link to follow your application at {{ company.name }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Here's your link to see where each of your applications at {{ company.name }} "
        "stands:\n\n"
        "{{ portal.url }}\n\n"
        "It's yours alone and works for 30 days. If you didn't ask for it, you can "
        "ignore this email.\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.INTERVIEW_SCHEDULED, "es"): Text(
        "Entrevista confirmada: {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Tu entrevista ({{ interview.title }}) quedó agendada:\n\n"
        "{{ interview.when }}\n"
        "{{ interview.where }}\n\n"
        "Te enviamos la invitación para tu calendario. Si necesitas cambiar el horario, "
        "puedes hacerlo aquí:\n\n"
        "{{ portal.url }}\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.INTERVIEW_SCHEDULED, "en"): Text(
        "Interview confirmed: {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "Your interview ({{ interview.title }}) is scheduled:\n\n"
        "{{ interview.when }}\n"
        "{{ interview.where }}\n\n"
        "The invitation for your calendar is attached. If you need another time, you can "
        "change it here:\n\n"
        "{{ portal.url }}\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
    (TemplateKind.INTERVIEW_REMINDER, "es"): Text(
        "Recordatorio: tu entrevista para {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Te recordamos tu entrevista ({{ interview.title }}):\n\n"
        "{{ interview.when }}\n"
        "{{ interview.where }}\n\n"
        "Si necesitas cambiar el horario: {{ portal.url }}\n\n"
        "¡Mucho éxito!\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.INTERVIEW_REMINDER, "en"): Text(
        "Reminder: your interview for {{ job.title }}",
        "Hi {{ candidate.first_name }},\n\n"
        "A reminder of your interview ({{ interview.title }}):\n\n"
        "{{ interview.when }}\n"
        "{{ interview.where }}\n\n"
        "If you need another time: {{ portal.url }}\n\n"
        "Good luck!\nThe {{ company.name }} team",
    ),
    (TemplateKind.INTERVIEW_CANCELLED, "es"): Text(
        "Cancelamos tu entrevista para {{ job.title }}",
        "Hola, {{ candidate.first_name }}:\n\n"
        "Tuvimos que cancelar tu entrevista ({{ interview.title }}) del "
        "{{ interview.when }}. Lamentamos el cambio.\n\n"
        "Te escribiremos pronto con los siguientes pasos. Mientras, puedes ver tu proceso "
        "aquí:\n\n"
        "{{ portal.url }}\n\n"
        "Saludos,\nEl equipo de {{ company.name }}",
    ),
    (TemplateKind.INTERVIEW_CANCELLED, "en"): Text(
        "Your interview for {{ job.title }} is cancelled",
        "Hi {{ candidate.first_name }},\n\n"
        "We had to cancel your interview ({{ interview.title }}) on "
        "{{ interview.when }}. We're sorry for the change.\n\n"
        "We'll write to you soon with the next steps. Meanwhile, you can follow your "
        "application here:\n\n"
        "{{ portal.url }}\n\n"
        "Best,\nThe {{ company.name }} team",
    ),
}


class TemplateError(ValueError):
    def __init__(self, unknown: list[str], broken: bool = False) -> None:
        super().__init__(", ".join(unknown) or "unbalanced braces")
        self.unknown = unknown
        self.broken = broken


def check(kind: str, *texts: str) -> None:
    """Every `{{ … }}` must be a variable this kind of email offers."""
    allowed = set(VARIABLES[kind])
    unknown: list[str] = []
    for text in texts:
        for name in TOKEN.findall(text):
            if name not in allowed and name not in unknown:
                unknown.append(name or "{{ }}")
        leftover = TOKEN.sub("", text)
        if "{{" in leftover or "}}" in leftover:
            raise TemplateError(unknown, broken=True)
    if unknown:
        raise TemplateError(unknown)


def render(text: str, values: dict[str, str]) -> str:
    return TOKEN.sub(lambda match: values.get(match.group(1), match.group(0)), text)


def unrendered(text: str) -> bool:
    """Whether `{{ }}` is left that no one will fill: the late ones are the worker's."""
    leftover = TOKEN.sub(lambda match: "" if match.group(1) in LATE else match.group(0), text)
    return "{{" in leftover or "}}" in leftover
