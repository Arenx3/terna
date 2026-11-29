"""The labeled set through the real matching, and how it did.

Each résumé goes through the same steps as in production: split into passages,
redacted, embedded by the local model, matched. The verdicts are compared with
the labels, per verdict (precision and recall), overall (accuracy) and for the
evidence (does it cite the line a person would?). Floors are set a little under
the current results: a change that makes the matching worse fails CI.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from screening import dictionary, matching, redaction
from screening.analysis import AnalysisPassage, as_analysis
from screening.evaluation.cases import MEETS, NO, PARTIAL, RESUMES, Case, LabeledResume
from screening.extraction import Line, split
from screening.periods import find_periods

# Dates in the set are judged as of this day, so years of experience never drift.
TODAY = date(2026, 11, 1)
VERDICTS = (MEETS, PARTIAL, NO)

# The floors CI holds the matching to (see docs/evaluation.md for where they come from).
FLOORS = {
    "accuracy": 0.85,
    "precision.meets": 0.90,
    "recall.meets": 0.85,
    "precision.no_evidence": 0.80,
    "recall.no_evidence": 0.90,
    "evidence": 0.90,
}

Encoder = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class Outcome:
    source: str
    case: Case
    got: str
    # Whether the evidence cites the expected line; None when there's nothing to cite.
    cited: bool | None


def _passages(resume: LabeledResume) -> list[AnalysisPassage]:
    raw = [
        {
            "page": 1,
            "position": position,
            "section": passage.section,
            "text": passage.text,
            "periods": [period.as_dict() for period in find_periods(passage.text, TODAY)],
        }
        for position, passage in enumerate(split([Line(1, line) for line in resume.lines]))
    ]
    redaction.redact(raw, resume.name)
    return [
        as_analysis(
            p["position"] + 1,
            p["position"],
            p["section"],
            p["text"],
            p["redacted"],
            p["redactions"],
            p["periods"],
        )
        for p in raw
    ]


def _judge(
    source: str,
    passages: list[AnalysisPassage],
    texts: dict[int, str],
    cases: list[Case],
    job_language: str,
    encode: Encoder,
) -> list[Outcome]:
    language = redaction.language_of([p.redacted for p in passages])
    vectors = encode([case.requirement for case in cases] + [p.redacted for p in passages])
    need_vectors, passage_vectors = vectors[: len(cases)], vectors[len(cases) :]
    needs = [matching.Need(i, case.requirement, case.kind) for i, case in enumerate(cases)]
    similarity = {
        i: {
            p.id: sum(a * b for a, b in zip(need_vectors[i], vector, strict=True))
            for p, vector in zip(passages, passage_vectors, strict=True)
        }
        for i in range(len(cases))
    }
    results = matching.screen(
        needs,
        passages,
        job_language=job_language,
        resume_language=language,
        entries=dictionary.built_in_entries(),
        similarity=similarity,
        today=TODAY,
    )
    outcomes = []
    for case, result in zip(cases, results, strict=True):
        cited = None
        if case.evidence is not None:
            cited = any(case.evidence in texts[item["passage"]] for item in result.evidence)
        outcomes.append(Outcome(source, case, result.verdict, cited))
    return outcomes


def evaluate(encode: Encoder, extra: Iterable[dict] = ()) -> list[Outcome]:
    """Every labeled case, judged. `extra` adds people's corrections, as exported."""
    outcomes = []
    for resume in RESUMES:
        passages = _passages(resume)
        texts = {p.id: p.masked for p in passages}
        outcomes += _judge(
            resume.name, passages, texts, list(resume.cases), resume.job_language, encode
        )
    for number, item in enumerate(extra, start=1):
        passages = [
            as_analysis(i + 1, i, p["section"], p["text"], p["text"], [], p["periods"])
            for i, p in enumerate(item["passages"])
        ]
        case = Case(
            item["requirement"]["text"],
            item["decided"],
            kind=item["requirement"]["kind"],
            why="a recruiter's correction",
        )
        outcomes += _judge(
            f"correction {number}", passages, {}, [case], item["job_language"], encode
        )
    return outcomes


def metrics(outcomes: list[Outcome]) -> dict[str, float]:
    expected = Counter(o.case.expected for o in outcomes)
    predicted = Counter(o.got for o in outcomes)
    right = Counter(o.got for o in outcomes if o.got == o.case.expected)
    out = {"accuracy": sum(right.values()) / len(outcomes) if outcomes else 0.0}
    for verdict in VERDICTS:
        out[f"precision.{verdict}"] = (
            right[verdict] / predicted[verdict] if predicted[verdict] else 1.0
        )
        out[f"recall.{verdict}"] = right[verdict] / expected[verdict] if expected[verdict] else 1.0
    citable = [o for o in outcomes if o.cited is not None]
    out["evidence"] = sum(o.cited for o in citable) / len(citable) if citable else 1.0
    return out


def failures(scores: dict[str, float], floors: dict[str, float] = FLOORS) -> list[str]:
    return [
        f"{name}: {scores[name]:.2f} is below its floor of {floor:.2f}"
        for name, floor in floors.items()
        if scores[name] < floor
    ]


def report(outcomes: list[Outcome], scores: dict[str, float], floors=FLOORS) -> str:
    """The results as Markdown, for a CI job summary and docs/evaluation.md."""
    expected = Counter(o.case.expected for o in outcomes)
    lines = [
        "## Matching quality",
        "",
        f"{len(outcomes)} labeled requirements over "
        f"{len({o.source for o in outcomes})} résumés, Spanish and English.",
        "",
        "| Verdict | Precision | Recall | Cases |",
        "|---|---|---|---|",
    ]
    for verdict in VERDICTS:
        lines.append(
            f"| {verdict} | {scores[f'precision.{verdict}']:.2f} "
            f"| {scores[f'recall.{verdict}']:.2f} | {expected[verdict]} |"
        )
    lines += [
        "",
        f"**Accuracy:** {scores['accuracy']:.2f} · "
        f"**Evidence on the expected line:** {scores['evidence']:.2f}",
        "",
        "| Metric | Result | Floor |",
        "|---|---|---|",
    ]
    for name, floor in floors.items():
        mark = "✅" if scores[name] >= floor else "❌"
        lines.append(f"| {name} | {scores[name]:.2f} | {floor:.2f} {mark} |")
    misses = [o for o in outcomes if o.got != o.case.expected or o.cited is False]
    if misses:
        lines += [
            "",
            "### Where it disagrees with people",
            "",
            "| Résumé | Requirement | Expected | Got | Evidence | What makes it hard |",
            "|---|---|---|---|---|---|",
        ]
        for o in misses:
            cited = {True: "right line", False: "wrong line", None: "—"}[o.cited]
            lines.append(
                f"| {o.source} | {o.case.requirement} | {o.case.expected} | {o.got} "
                f"| {cited} | {o.case.why or '—'} |"
            )
    return "\n".join(lines) + "\n"


def load_cases(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
