"""An interview's time and place, written for a person: in their language and their
time zone, the way they'd say it."""

from datetime import datetime

from interviews.models import Interview
from interviews.slots import zone

WEEKDAYS = {
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
MONTHS = {
    "es": (
        "enero",
        "febrero",
        "marzo",
        "abril",
        "mayo",
        "junio",
        "julio",
        "agosto",
        "septiembre",
        "octubre",
        "noviembre",
        "diciembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}
MODES = {
    "es": {"video": "Videollamada", "in_person": "En persona", "phone": "Por teléfono"},
    "en": {"video": "Video call", "in_person": "In person", "phone": "Phone call"},
}


def when(moment: datetime, timezone_name: str, language: str) -> str:
    """ "martes 9 de diciembre de 2026, 10:00 (America/Mexico_City)"."""
    language = language if language in WEEKDAYS else "es"
    tz_name = timezone_name or "UTC"
    local = moment.astimezone(zone(tz_name))
    weekday = WEEKDAYS[language][local.weekday()]
    month = MONTHS[language][local.month - 1]
    clock = f"{local:%H:%M}"
    if language == "es":
        return f"{weekday} {local.day} de {month} de {local.year}, {clock} ({tz_name})"
    return f"{weekday}, {month} {local.day}, {local.year}, {clock} ({tz_name})"


def where(interview: Interview, language: str) -> str:
    language = language if language in MODES else "es"
    mode = MODES[language][interview.mode]
    return f"{mode}: {interview.location}" if interview.location else mode
