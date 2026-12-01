"""Searching what candidates said in their recorded answers: by their words, and by
what they meant. Both read the redacted transcript only, so a search finds what
someone said about a topic, never who they are.

Words go through Postgres full-text search, in the configuration of the language the
answer was given in. Meaning needs the query's vector, and only the ml worker runs
the model: the first search for a text asks it, answers with the words alone, and the
next look (a second later) finds the vector cached.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

from django.contrib.postgres.search import SearchQuery, SearchRank
from django.core.cache import cache
from django.db.models import F, QuerySet
from pgvector.django import CosineDistance

from answers.models import Transcript, TranscriptSegment
from candidates.models import Application
from screening import embeddings

CONFIGS = {"es": "spanish", "en": "english"}
MAX_QUERY = 200
WORD_RESULTS = 40
MEANING_RESULTS = 15
# How close a stretch must be to count as saying the same. A short query against a
# spoken stretch scores low: measured with the real model, unrelated queries ("me
# gusta cocinar") reached 0.38, and related ones ("trabajo en equipo", or "teamwork
# with product" across languages) 0.50 and up. Missing a borderline answer is better
# than showing noise as evidence.
MIN_SIMILARITY = 0.45
QUERY_VECTOR_SECONDS = 24 * 60 * 60
# How long a query waits for the ml worker before it's asked again.
ASKED_SECONDS = 60

TOKEN = re.compile(r"[\w']+")


def config_for(language: str) -> str:
    """The text search configuration for a transcript in this language."""
    return CONFIGS.get(language, "simple")


def normalized(query: str) -> str:
    return " ".join(query.split())[:MAX_QUERY]


def _key(query: str) -> str:
    digest = hashlib.sha256(f"{embeddings.name()}\0{query.casefold()}".encode()).hexdigest()
    return f"answers:query-vector:{digest}"


def store_vector(query: str, vector: list[float]) -> None:
    cache.set(_key(normalized(query)), vector, QUERY_VECTOR_SECONDS)


def vector_for(query: str) -> list[float] | None:
    """The query's meaning if the ml worker already worked it out; else it's asked to."""
    from answers.tasks import embed_query

    key = _key(normalized(query))
    vector = cache.get(key)
    if vector is None and cache.add(f"{key}:asked", True, ASKED_SECONDS):
        embed_query.delay(query)
    return vector


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def terms_of(query: str) -> list[str]:
    """The words a search looks for, as stems to compare with: "experiencias" finds
    "experiencia". Excluded words (`-java`) and `or` are left out."""
    stems = []
    for raw in query.split():
        if raw.startswith("-"):
            continue
        for token in TOKEN.findall(raw):
            folded = fold(token)
            if len(folded) < 2 or folded == "or":
                continue
            stems.append(folded if len(folded) <= 4 else folded[:-2])
    return stems


def _matches(word: str, stems: list[str]) -> bool:
    folded = fold(word)
    return any(folded.startswith(stem) for stem in stems)


def highlights(text: str, stems: list[str]) -> list[list[int]]:
    """Where in the text, as shown, the searched words are: [[start, end], ...]."""
    return [
        [match.start(), match.end()]
        for match in TOKEN.finditer(text)
        if _matches(match.group(), stems)
    ]


def moment(segment: TranscriptSegment, stems: list[str]) -> float:
    """The second the first searched word was said, or the stretch's start."""
    for start, _end, word, _probability in segment.words:
        if _matches(word, stems):
            return start
    return segment.start


@dataclass
class Found:
    by_words: list[TranscriptSegment] = field(default_factory=list)
    by_meaning: list[TranscriptSegment] = field(default_factory=list)
    meaning_ready: bool = False


def search(applications: QuerySet[Application], query: str) -> Found:
    """The stretches of these applications' answers that say it: in its words first,
    then in other words."""
    segments = TranscriptSegment.objects.filter(
        transcript__status=Transcript.Status.READY,
        transcript__answer__request__application__in=applications,
    ).select_related(
        "transcript__answer__question",
        "transcript__answer__request__application__job",
        "transcript__answer__request__application__candidate",
    )
    found = Found()
    words = SearchQuery(query, config=F("transcript__search_config"), search_type="websearch")
    found.by_words = list(
        segments.filter(search=words)
        .annotate(rank=SearchRank(F("search"), words))
        .order_by("-rank", "pk")[:WORD_RESULTS]
    )

    vector = vector_for(query)
    if vector is None:
        return found
    found.meaning_ready = True
    seen = [segment.pk for segment in found.by_words]
    found.by_meaning = list(
        segments.filter(transcript__embedding_model=embeddings.name())
        .exclude(embedding=None)
        .exclude(pk__in=seen)
        .annotate(distance=CosineDistance("embedding", vector))
        .filter(distance__lte=1 - MIN_SIMILARITY)
        .order_by("distance", "pk")[:MEANING_RESULTS]
    )
    return found
