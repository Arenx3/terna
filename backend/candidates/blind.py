"""Blind review: the team judges the evidence, not who the person is.

While a job is in blind review, its candidates are "Candidatura #A7F3" in every
response: no name, contact data or school ever reaches the browser, and the
résumé is shown with that data hidden. Someone can reveal one candidate, with a
reason, and that goes to the audit log. Emails to the candidate still go out
with their real name: it's the team that's blind, not the conversation.

Hiding happens here, on the way out of the API. The data itself is untouched.
"""

import hashlib
import re

from django.conf import settings

from candidates.models import Application
from screening.analysis import mask
from screening.redaction import EMAIL, PHONE, KnownName, fold

LABELS = {"es": "Candidatura #{code}", "en": "Candidate #{code}"}
HIDDEN_CONTACT = "•••"

# Institutions, by the words that name them ("Universidad Autónoma de Querétaro",
# "Tecnológico de Monterrey", "University of Texas") and by well-known acronyms.
_LEAD = (
    r"Universidad|Universitat|Universidade|University|Instituto|Institute|Tecnol[oó]gico"
    r"|Tec|Colegio|College|Escuela|School|Academia|Academy|Polit[eé]cnico|Polytechnic"
    r"|Facultad|Faculty|Benem[eé]rita|Centro\s+Universitario"
)
_WORD = r"(?:[A-ZÁÉÍÓÚÑÜ][\w'’.&-]*|de|del|la|las|los|y|e|of|the|and|for|at|en)"
_CONNECTORS = re.compile(r"(?:\s+(?:de|del|la|las|los|y|e|of|the|and|for|at|en))+$")
INSTITUTION = re.compile(rf"\b(?:{_LEAD})\b(?:\s+{_WORD}){{0,6}}")
ACRONYMS = re.compile(
    r"\b(?:UNAM|IPN|ITESM|ITAM|UAM|UANL|UDG|UdeG|BUAP|UVM|UIA|UPAEP|UAQ|UABC|UACJ|UASLP"
    r"|ITESO|CETYS|UNITEC|Ibero|An[aá]huac|Tecmilenio|TecMilenio|MIT|UCLA|NYU|Harvard"
    r"|Stanford|Berkeley|Oxford)\b"
)


def hidden(application: Application) -> bool:
    """Whether the team sees this candidate without knowing who they are."""
    return application.job.blind_review and application.revealed_at is None


def code(application: Application) -> str:
    """Four characters that tell candidates apart and say nothing about them."""
    digest = hashlib.sha256(f"{settings.SECRET_KEY}:{application.pk}".encode()).hexdigest()
    return digest[:4].upper()


def language_of(request) -> str:
    language = getattr(getattr(request, "user", None), "language", "") or "es"
    return language if language in LABELS else "es"


def label(application: Application, language: str = "es") -> str:
    return LABELS.get(language, LABELS["es"]).format(code=code(application))


def _merged(spans: list[tuple[int, int]], text: str) -> list[tuple[int, int]]:
    """Spans in order, joined across the spaces between them ("Lucía" "Torres")."""
    out: list[list[int]] = []
    for start, end in sorted(spans):
        if out and (start <= out[-1][1] or not text[out[-1][1] : start].strip()):
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(start, end) for start, end in out]


def scrub(text: str, application: Application, language: str = "es") -> str:
    """Free text written about a candidate (a comment, an email) without their name,
    email address or phone number."""
    if not text:
        return text
    folded = fold(text)
    names = [(s.start, s.end) for s in KnownName.of(application.candidate.full_name).spans(folded)]
    contact = [m.span() for m in EMAIL.finditer(text)] + [
        m.span() for m in PHONE.finditer(text) if sum(ch.isdigit() for ch in m.group(0)) >= 8
    ]
    # Contact data first: a name inside an email address goes with the address.
    replacements = [(s, e, HIDDEN_CONTACT) for s, e in contact]
    replacements += [
        (s, e, label(application, language))
        for s, e in _merged(names, text)
        if not any(s < ce and cs < e for cs, ce in contact)
    ]
    out, cursor = [], 0
    for start, end, value in sorted(replacements):
        if start < cursor:
            continue
        out += [text[cursor:start], value]
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def school_spans(text: str) -> list[dict]:
    spans = []
    for match in INSTITUTION.finditer(text):
        name = _CONNECTORS.sub("", match.group(0))
        spans.append({"kind": "school", "start": match.start(), "end": match.start() + len(name)})
    spans += [
        {"kind": "school", "start": m.start(), "end": m.end()} for m in ACRONYMS.finditer(text)
    ]
    return spans


def blind_passage(text: str, redactions: list[dict]) -> tuple[str, list[dict]]:
    """A résumé line as a blind reviewer gets it: the same length as the original, with
    personal data and schools blanked out, and the spans that say what each blank was.
    Evidence positions still point at the right words."""
    spans = sorted(
        [*redactions, *school_spans(text)], key=lambda span: (span["start"], -span["end"])
    )
    kept: list[dict] = []
    for span in spans:
        if kept and span["start"] < kept[-1]["end"]:
            kept[-1] = {**kept[-1], "end": max(kept[-1]["end"], span["end"])}
        else:
            kept.append(dict(span))
    return mask(text, kept), kept


def generic_filename(filename: str) -> str:
    """The résumé's file name says whose it is: "CV Lucía Torres.pdf" becomes "CV.pdf"."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else "pdf"
    return f"CV.{extension}"
