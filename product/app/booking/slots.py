"""Interview slots (phase 8 design sections 1 and 3). Pure code, no I/O.

Free slots are generated from the interviewer's weekly hours in their time zone, at
least one working day ahead and within ten working days, never overlapping a busy block
(a booking, a live hold, or a provider busy time). All times are timezone aware; storage
is UTC. A slot is said in the candidate's zone with the zone named.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WEEKLY: dict[str, list[list[str]]] = {
    d: [["09:00", "12:00"], ["13:00", "17:00"]] for d in DAYS[:5]
}
# AU state or territory to its main time zone (candidate location to zone).
STATE_ZONES = {
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "VIC": "Australia/Melbourne",
    "TAS": "Australia/Hobart",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "NT": "Australia/Darwin",
    "WA": "Australia/Perth",
}
ZONE_NAMES = {
    "Australia/Sydney": "Sydney time",
    "Australia/Melbourne": "Melbourne time",
    "Australia/Hobart": "Hobart time",
    "Australia/Brisbane": "Brisbane time",
    "Australia/Adelaide": "Adelaide time",
    "Australia/Darwin": "Darwin time",
    "Australia/Perth": "Perth time",
}
PartOfDay = Literal["morning", "afternoon", "any"]


@dataclass(frozen=True)
class Slot:
    starts_at: datetime  # UTC
    ends_at: datetime

    def overlaps(self, other_start: datetime, other_end: datetime) -> bool:
        return self.starts_at < other_end and other_start < self.ends_at


@dataclass(frozen=True)
class Preference:
    days: tuple[str, ...] = ()  # "mon".."sun"
    part_of_day: PartOfDay = "any"
    not_before: date | None = None
    # Phase 8 evals: "between 9 am and 3 pm Perth time" (hours in the candidate's zone)
    from_hour: int | None = None
    to_hour: int | None = None


# Never offer a time outside these hours in the candidate's own zone (phase 8 evals: a
# Perth candidate was offered 6 am, Sydney's 9 am).
CIVIL_FROM, CIVIL_TO = 8, 18


def zone_for_location(location: str | None, default: str = "Australia/Sydney") -> str:
    if location:
        for state, zone in STATE_ZONES.items():
            if f" {state}" in f" {location.upper()}" or location.upper().endswith(state):
                return zone
        low = location.lower()
        for city, zone in (
            ("perth", "Australia/Perth"),
            ("brisbane", "Australia/Brisbane"),
            ("adelaide", "Australia/Adelaide"),
            ("melbourne", "Australia/Melbourne"),
            ("hobart", "Australia/Hobart"),
            ("darwin", "Australia/Darwin"),
        ):
            if city in low:
                return zone
    return default


def _working_days_after(start: date, n: int) -> date:
    d = start
    count = 0
    while count < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            count += 1
    return d


def free_slots(
    *,
    weekly: dict[str, list[list[str]]],
    tz: str,
    length_minutes: int,
    now: datetime,
    busy: Iterable[tuple[datetime, datetime]],
    min_working_days: int = 1,
    max_working_days: int = 10,
    step_minutes: int = 30,
) -> list[Slot]:
    """Every free slot in the window, earliest first."""
    zone = ZoneInfo(tz)
    local_now = now.astimezone(zone)
    first = _working_days_after(local_now.date(), min_working_days)
    last = _working_days_after(local_now.date(), max_working_days)
    blocks = [(a.astimezone(UTC), b.astimezone(UTC)) for a, b in busy]
    length = timedelta(minutes=length_minutes)
    out: list[Slot] = []
    day = first
    while day <= last:
        for start_s, end_s in weekly.get(DAYS[day.weekday()], []):
            start = datetime.combine(day, time.fromisoformat(start_s), zone)
            end = datetime.combine(day, time.fromisoformat(end_s), zone)
            t = start
            while t + length <= end:
                s = Slot(t.astimezone(UTC), (t + length).astimezone(UTC))
                if not any(s.overlaps(a, b) for a, b in blocks):
                    out.append(s)
                t += timedelta(minutes=step_minutes)
        day += timedelta(days=1)
    return out


def matches(slot: Slot, pref: Preference, candidate_tz: str) -> bool:
    local = slot.starts_at.astimezone(ZoneInfo(candidate_tz))
    if pref.days and DAYS[local.weekday()] not in pref.days:
        return False
    if pref.part_of_day == "morning" and local.hour >= 12:
        return False
    if pref.part_of_day == "afternoon" and local.hour < 12:
        return False
    end = slot.ends_at.astimezone(ZoneInfo(candidate_tz))
    if pref.from_hour is not None and local.hour < pref.from_hour:
        return False
    if pref.to_hour is not None and (end.hour, end.minute) > (pref.to_hour, 0):
        return False
    return not (pref.not_before and local.date() < pref.not_before)


def civil(slot: Slot, candidate_tz: str) -> bool:
    zone = ZoneInfo(candidate_tz)
    start, end = slot.starts_at.astimezone(zone), slot.ends_at.astimezone(zone)
    return start.hour >= CIVIL_FROM and (end.hour, end.minute) <= (CIVIL_TO, 0)


def offer(
    slots: Sequence[Slot],
    *,
    candidate_tz: str,
    pref: Preference | None = None,
    exclude: Iterable[datetime] = (),
    n: int = 3,
) -> list[Slot]:
    """Up to n slots, spread over different days where possible, earliest first."""
    skip = {e.astimezone(UTC) for e in exclude}
    pool = [
        s
        for s in slots
        if s.starts_at not in skip
        and civil(s, candidate_tz)
        and (pref is None or matches(s, pref, candidate_tz))
    ]
    chosen: list[Slot] = []
    days: set[date] = set()
    for s in pool:  # one per day first
        d = s.starts_at.astimezone(ZoneInfo(candidate_tz)).date()
        if d not in days:
            chosen.append(s)
            days.add(d)
        if len(chosen) == n:
            return chosen
    for s in pool:
        if s not in chosen:
            chosen.append(s)
        if len(chosen) == n:
            break
    return sorted(chosen, key=lambda s: s.starts_at)


def say(slot: Slot, candidate_tz: str) -> str:
    """'Tuesday 25 November at 10:00 am Sydney time'. Digits are allowed in booking lines."""
    local = slot.starts_at.astimezone(ZoneInfo(candidate_tz))
    hour = local.strftime("%I").lstrip("0") or "12"
    when = f"{hour}:{local.strftime('%M')} {local.strftime('%p').lower()}"
    zone = ZONE_NAMES.get(candidate_tz, candidate_tz)
    return f"{local.strftime('%A')} {local.day} {local.strftime('%B')} at {when} {zone}"
