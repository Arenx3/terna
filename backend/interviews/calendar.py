"""Calendar invitations (iCalendar, RFC 5545), so an interview lands in whatever
calendar each person uses: Google, Outlook, Apple. No account with any of them.

One event per interview, with the interview's id as its UID. A new time is the same
event with a higher SEQUENCE; a cancellation is the same event, cancelled. Times are
in UTC, so every calendar shows them in its owner's own time zone.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr

from django.conf import settings
from django.utils import timezone

from interviews.models import Interview

PRODID = "-//Terna//Interviews//EN"


@dataclass(frozen=True)
class Attendee:
    name: str
    email: str


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _text(value: str) -> str:
    """A TEXT value, escaped (RFC 5545 §3.3.11)."""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _param(value: str) -> str:
    """A parameter value: quoted, without the characters a quoted one can't hold."""
    return '"' + value.replace('"', "'").replace("\n", " ") + '"'


def _fold(line: str) -> str:
    """Lines of at most 75 octets, continued with a space (RFC 5545 §3.1)."""
    encoded = line.encode()
    if len(encoded) <= 75:
        return line
    parts: list[str] = []
    current = b""
    limit = 75
    for char in line:
        piece = char.encode()
        if len(current) + len(piece) > limit:
            parts.append(current.decode())
            current = b""
            limit = 74  # the leading space of a continuation counts
        current += piece
    parts.append(current.decode())
    return "\r\n ".join(parts)


def _organizer() -> str:
    _, address = parseaddr(settings.DEFAULT_FROM_EMAIL)
    return address or "no-reply@terna.localhost"


def invitation(
    interview: Interview,
    *,
    summary: str,
    description: str,
    organizer_name: str,
    attendees: list[Attendee],
    cancel: bool = False,
) -> str:
    """The .ics for this interview, as a request, or as its cancellation."""
    lines = [
        "BEGIN:VCALENDAR",
        f"PRODID:{PRODID}",
        "VERSION:2.0",
        "CALSCALE:GREGORIAN",
        f"METHOD:{'CANCEL' if cancel else 'REQUEST'}",
        "BEGIN:VEVENT",
        f"UID:{interview.id}@terna",
        f"SEQUENCE:{interview.sequence}",
        f"DTSTAMP:{_stamp(timezone.now())}",
        f"DTSTART:{_stamp(interview.starts_at)}",
        f"DTEND:{_stamp(interview.ends_at)}",
        f"SUMMARY:{_text(summary)}",
        f"DESCRIPTION:{_text(description)}",
        f"STATUS:{'CANCELLED' if cancel else 'CONFIRMED'}",
        f"ORGANIZER;CN={_param(organizer_name)}:mailto:{_organizer()}",
    ]
    if interview.location:
        if interview.mode == Interview.Mode.VIDEO and interview.location.startswith("http"):
            lines.append(f"URL:{interview.location}")
        lines.append(f"LOCATION:{_text(interview.location)}")
    lines += [
        f"ATTENDEE;CN={_param(person.name)};ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;"
        f"RSVP=FALSE:mailto:{person.email}"
        for person in attendees
    ]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
