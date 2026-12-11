"""Fixed rules for which weeks a regional disruption takes out of the baseline.

From Ask Ray, 2026-12-10 (ray_080a131fb7), written down before any data is
looked at, so the stock outcome never decides whether a week counts:

- An event qualifies when it removes at least 5% of the relevant capacity at
  the Gulf Coast (refining, crude ports, upstream supply) or 10% at Cushing
  (pipelines in or out, storage), for at least 48 hours (two calendar days).
- It is severe when it removes at least 20%, or lasts at least 7 days.
- It excludes every EIA week (Saturday to Friday) that it overlaps, plus the
  next 2 complete weeks after restoration (4 if severe), as recovery.
- Locations are separate: a Gulf Coast event does not exclude Cushing weeks.
- Routine maintenance and the year-end tax draw (ray_d18c792ec3) are normal
  seasonality and are never entered here.

Entries are those load_regional_disruptions accepted (dates as YYYY-MM-DD).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

THRESHOLD_PCT = {"gulf_coast": 5, "cushing": 10}
MIN_DAYS = 2  # 48 hours
SEVERE_PCT = 20
SEVERE_DAYS = 7
RECOVERY_WEEKS = 2
SEVERE_RECOVERY_WEEKS = 4
WEEK_DAYS = 7
SATURDAY = 5  # date.weekday(); EIA weeks run Saturday to Friday


def _end(entry: dict, as_of: date | None) -> date:
    if entry["restoration"] is not None:
        return date.fromisoformat(entry["restoration"])
    if as_of is None:
        raise ValueError(f"{entry['disruption_id']} is ongoing: pass as_of")
    return as_of


def _days(entry: dict, as_of: date | None) -> int:
    return (_end(entry, as_of) - date.fromisoformat(entry["start"])).days


def qualifies(entry: dict, *, as_of: date | None = None) -> bool:
    """At least the location's threshold of capacity, for at least 48 hours."""
    return (
        entry["capacity_lost_pct"] >= THRESHOLD_PCT[entry["location"]]
        and _days(entry, as_of) >= MIN_DAYS
    )


def severe(entry: dict, *, as_of: date | None = None) -> bool:
    """At least 20% of capacity, or at least 7 days."""
    return entry["capacity_lost_pct"] >= SEVERE_PCT or _days(entry, as_of) >= SEVERE_DAYS


def excluded_weeks(
    entries: Iterable[dict],
    location: str,
    week_endings: Iterable[str],
    *,
    statuses: tuple[str, ...] = ("confirmed",),
    as_of: date | None = None,
) -> dict[str, list[str]]:
    """The weeks (by week-ending date) to leave out for one location.

    Returns {week_ending: [disruption ids]} for only the weeks excluded, ids in
    the order of the entries. Only entries whose status is in `statuses` count
    (uncertain ones are for a sensitivity check). An ongoing entry
    (restoration null) excludes every week from its start; `as_of` is needed
    to judge its length.
    """
    weeks = sorted(week_endings)
    out: dict[str, list[str]] = {}
    for entry in entries:
        if entry["location"] != location or entry["status"] not in statuses:
            continue
        if not qualifies(entry, as_of=as_of):
            continue
        start = date.fromisoformat(entry["start"])
        restored = None if entry["restoration"] is None else date.fromisoformat(entry["restoration"])
        last = None  # first day of the last recovery week, by the calendar
        if restored is not None:
            tail = SEVERE_RECOVERY_WEEKS if severe(entry, as_of=as_of) else RECOVERY_WEEKS
            # The first complete week starts on the first Saturday after restoration.
            saturday = restored + timedelta(days=(SATURDAY - restored.weekday() - 1) % WEEK_DAYS + 1)
            last = saturday + timedelta(days=WEEK_DAYS * (tail - 1))
        for week in weeks:
            end = date.fromisoformat(week)
            first = end - timedelta(days=WEEK_DAYS - 1)
            if end < start or (last is not None and first > last):
                continue
            out.setdefault(week, []).append(entry["disruption_id"])
    return {week: out[week] for week in sorted(out)}


LOCATIONS = ("cushing", "gulf_coast")


def entries_as_of(entries: Iterable[dict], as_of: date) -> list[dict]:
    """The entries as they stood on as_of, so no later knowledge leaks in.

    An event that started after as_of is left out. One restored after as_of
    is treated as still ongoing (restoration None). The input is not changed.
    """
    out = []
    for entry in entries:
        if date.fromisoformat(entry["start"]) > as_of:
            continue
        if entry["restoration"] is not None and date.fromisoformat(entry["restoration"]) > as_of:
            entry = dict(entry, restoration=None)
        out.append(entry)
    return out


def regional_exclusions(
    entries: Iterable[dict],
    week_endings: Iterable[str],
    *,
    statuses: tuple[str, ...] = ("confirmed",),
    as_of: date | None = None,
) -> dict[str, dict[str, list[str]]]:
    """excluded_weeks for Cushing and the Gulf Coast: {location: {week: [ids]}}."""
    entries = list(entries)
    weeks = list(week_endings)
    return {
        location: excluded_weeks(entries, location, weeks, statuses=statuses, as_of=as_of)
        for location in LOCATIONS
    }
