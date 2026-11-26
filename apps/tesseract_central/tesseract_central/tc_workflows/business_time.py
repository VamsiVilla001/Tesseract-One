"""Business-time arithmetic: pure functions of (calendar version, instants). No database access.

Instants are naive UTC datetimes (how TC stores time). Working intervals are expressed in the
calendar's IANA timezone, so daylight-saving shifts are handled by converting each local day.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_DAYS = 3660  # safety bound: never loop forever on an empty calendar


@dataclass(frozen=True)
class Calendar:
    name: str
    tz: str
    intervals: tuple  # per weekday index: tuple of (start_minute, end_minute)
    holidays: frozenset  # of date


def _mins(t) -> int:
    if isinstance(t, timedelta):
        return int(t.total_seconds() // 60)
    if isinstance(t, str):
        h, m, *_ = t.split(":")
        return int(h) * 60 + int(m)
    return t.hour * 60 + t.minute


def from_doc(doc) -> Calendar:
    per_day: list[list] = [[] for _ in range(7)]
    for row in doc.intervals:
        per_day[WEEKDAYS.index(row.weekday)].append((_mins(row.start_time), _mins(row.end_time)))
    return Calendar(
        name=doc.name,
        tz=doc.timezone,
        intervals=tuple(tuple(sorted(d)) for d in per_day),
        holidays=frozenset(h.holiday_date if isinstance(h.holiday_date, date) else date.fromisoformat(str(h.holiday_date)) for h in doc.holidays),
    )


def _day_windows(cal: Calendar, day: date):
    """Working windows of one local calendar day as naive-UTC (start, end) pairs."""
    if day in cal.holidays:
        return
    zone = ZoneInfo(cal.tz)
    midnight = datetime(day.year, day.month, day.day, tzinfo=zone)
    for start, end in cal.intervals[day.weekday()]:
        a = (midnight + timedelta(minutes=start)).astimezone(timezone.utc).replace(tzinfo=None)
        b = (midnight + timedelta(minutes=end)).astimezone(timezone.utc).replace(tzinfo=None)
        if b > a:
            yield a, b


def _local_date(cal: Calendar, utc: datetime) -> date:
    return utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(cal.tz)).date()


def minutes_between(cal: Calendar, start: datetime, end: datetime) -> int:
    """Business minutes inside [start, end). Zero when end <= start."""
    if end <= start:
        return 0
    total = 0.0
    day = _local_date(cal, start) - timedelta(days=1)
    last = _local_date(cal, end) + timedelta(days=1)
    while day <= last:
        for a, b in _day_windows(cal, day):
            lo, hi = max(a, start), min(b, end)
            if hi > lo:
                total += (hi - lo).total_seconds()
        day += timedelta(days=1)
    return int(total // 60)


def add_minutes(cal: Calendar, start: datetime, minutes: int) -> datetime | None:
    """The instant at which `minutes` business minutes have elapsed after `start`.
    Returns None when the calendar has no working time within the safety bound."""
    remaining = max(0, int(minutes)) * 60.0
    if remaining == 0:
        return start
    day = _local_date(cal, start) - timedelta(days=1)
    for _ in range(MAX_DAYS):
        for a, b in _day_windows(cal, day):
            lo = max(a, start)
            if b <= lo:
                continue
            span = (b - lo).total_seconds()
            if span >= remaining:
                return lo + timedelta(seconds=remaining)
            remaining -= span
        day += timedelta(days=1)
    return None
