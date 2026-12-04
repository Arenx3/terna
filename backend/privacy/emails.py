"""The emails a data request sends the person: confirm it, and how it ended.

Written here rather than as company templates: they're the law's process, the
same for every company, in the person's language.
"""

from django.conf import settings

from privacy.models import DataRequest

KINDS = {
    "es": {
        "access": "acceso a tus datos",
        "rectification": "rectificación de tus datos",
        "cancellation": "cancelación (borrado) de tus datos",
        "opposition": "oposición al uso de tus datos",
    },
    "en": {
        "access": "access to your data",
        "rectification": "rectification of your data",
        "cancellation": "erasure of your data",
        "opposition": "objection to the use of your data",
    },
}

TEXTS = {
    "es": {
        "confirm": (
            "Confirma tu solicitud {reference}",
            "Recibimos tu solicitud de {kind} en {company}.\n\n"
            "Confírmala en este enlace (vale 48 horas):\n{url}\n\n"
            "Si no la pediste, ignora este correo: no se hará nada.",
        ),
        "export": (
            "Tus datos están listos ({reference})",
            "Atendimos tu solicitud de {kind} en {company}.\n\n"
            "Descarga tus datos aquí (el enlace vale 7 días):\n{url}\n",
        ),
        "resolved": (
            "Atendimos tu solicitud {reference}",
            "Atendimos tu solicitud de {kind} en {company}.\n\n{resolution}",
        ),
        "rejected": (
            "Sobre tu solicitud {reference}",
            "No pudimos atender tu solicitud de {kind} en {company}, por este motivo:\n\n"
            "{resolution}",
        ),
    },
    "en": {
        "confirm": (
            "Confirm your request {reference}",
            "We received your request for {kind} at {company}.\n\n"
            "Confirm it with this link (valid for 48 hours):\n{url}\n\n"
            "If you didn't ask for it, ignore this email: nothing will happen.",
        ),
        "export": (
            "Your data is ready ({reference})",
            "We answered your request for {kind} at {company}.\n\n"
            "Download your data here (the link is valid for 7 days):\n{url}\n",
        ),
        "resolved": (
            "We answered your request {reference}",
            "We answered your request for {kind} at {company}.\n\n{resolution}",
        ),
        "rejected": (
            "About your request {reference}",
            "We couldn't answer your request for {kind} at {company}, for this reason:\n\n"
            "{resolution}",
        ),
    },
}


def compose(request: DataRequest, what: str, company: str, url: str = "") -> tuple[str, str]:
    language = request.language if request.language in TEXTS else "es"
    subject, body = TEXTS[language][what]
    values = {
        "reference": request.reference,
        "kind": KINDS[language][request.kind],
        "company": company,
        "url": url,
        "resolution": request.resolution,
    }
    return subject.format(**values), body.format(**values).strip() + "\n"


def app_url(path: str) -> str:
    return f"{settings.PUBLIC_APP_URL.rstrip('/')}{path}"
