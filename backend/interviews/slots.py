"""The times an interview can start: when every interviewer on the panel is free.

Each person's free time is their weekly hours, in their own time zone, minus their
time off and the interviews they already hold. The panel's is where all of those
overlap. Starts fall on the hour and the half hour (UTC), from some hours ahead, so
nobody is booked for the next ten minutes.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from interviews.models import Interview, PanelSeat, Schedule, TimeOff

STEP = timedelta(minutes=30)
NOTICE = timedelta(hours=12)
MAX_SLOTS = 300

Span = tuple[datetime, datetime]


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _clock(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def weekly_spans(schedule: Schedule, start: datetime, end: datetime) -> list[Span]:
    """Their weekly hours as real stretches of time between `start` and `end` (UTC)."""
    tz = zone(schedule.timezone)
    first: date = start.astimezone(tz).date() - timedelta(days=1)
    last: date = end.astimezone(tz).date() + timedelta(days=1)
    spans: list[Span] = []
    day = first
    while day <= last:
        for block in schedule.weekly:
            if block.get("weekday") != day.weekday():
                continue
            opens = datetime.combine(day, _clock(block["start"]), tz).astimezone(UTC)
            closes = datetime.combine(day, _clock(block["end"]), tz).astimezone(UTC)
            low, high = max(opens, start), min(closes, end)
            if low < high:
                spans.append((low, high))
        day += timedelta(days=1)
    return merge(spans)


def merge(spans: Iterable[Span]) -> list[Span]:
    merged: list[Span] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


def subtract(spans: list[Span], busy: list[Span]) -> list[Span]:
    free: list[Span] = []
    for low, high in spans:
        cursor = low
        for busy_low, busy_high in merge(busy):
            if busy_high <= cursor or busy_low >= high:
                continue
            if busy_low > cursor:
                free.append((cursor, busy_low))
            cursor = max(cursor, busy_high)
        if cursor < high:
            free.append((cursor, high))
    return free


def intersect(first: list[Span], second: list[Span]) -> list[Span]:
    both: list[Span] = []
    i = j = 0
    while i < len(first) and j < len(second):
        low = max(first[i][0], second[j][0])
        high = min(first[i][1], second[j][1])
        if low < high:
            both.append((low, high))
        if first[i][1] < second[j][1]:
            i += 1
        else:
            j += 1
    return both


def _next_step(moment: datetime) -> datetime:
    base = moment.replace(minute=0, second=0, microsecond=0)
    while base < moment:
        base += STEP
    return base


def missing_hours(interview: Interview) -> list:
    """Interviewers on the panel who haven't said when they can interview."""
    panel = list(interview.seats.values_list("user_id", flat=True))
    with_hours = set(
        Schedule.objects.filter(user_id__in=panel)
        .exclude(weekly=[])
        .values_list("user_id", flat=True)
    )
    return [user for user in panel if user not in with_hours]


def free_starts(interview: Interview, now: datetime | None = None) -> list[datetime]:
    """Every time this interview could start, earliest first."""
    now = now or timezone.now()
    start = max(interview.window_starts_at, now + NOTICE)
    end = interview.window_ends_at
    if start >= end:
        return []
    panel = list(interview.seats.values_list("user_id", flat=True))
    schedules = {s.user_id: s for s in Schedule.objects.filter(user_id__in=panel)}
    if not panel or len(schedules) < len(panel):
        return []

    common: list[Span] | None = None
    for user in panel:
        busy = [
            (seat.starts_at, seat.ends_at)
            for seat in PanelSeat.objects.filter(user_id=user, starts_at__isnull=False)
            .exclude(interview=interview)
            .filter(starts_at__lt=end, ends_at__gt=start)
        ]
        busy += list(
            TimeOff.objects.filter(user_id=user, starts_at__lt=end, ends_at__gt=start).values_list(
                "starts_at", "ends_at"
            )
        )
        free = subtract(weekly_spans(schedules[user], start, end), busy)
        common = free if common is None else intersect(common, free)
        if not common:
            return []

    length = timedelta(minutes=interview.duration_minutes)
    starts: list[datetime] = []
    for low, high in common or []:
        moment = _next_step(low)
        while moment + length <= high and len(starts) < MAX_SLOTS:
            starts.append(moment)
            moment += STEP
    return starts
