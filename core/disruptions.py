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
    recovery_weeks: int | dict[str, int] | None = None,
) -> dict[str, list[str]]:
    """The weeks (by week-ending date) to leave out for one location.

    Returns {week_ending: [disruption ids]} for only the weeks excluded, ids in
    the order of the entries. Only entries whose status is in `statuses` count
    (uncertain ones are for a sensitivity check). An ongoing entry
    (restoration null) excludes every week from its start; `as_of` is needed
    to judge its length.
    recovery_weeks is for sensitivity checks: one number of complete weeks
    after restoration for every event, or a number per kind (kinds not listed
    keep the severity rule). None (the default) is the severity rule: 2, or 4
    if severe.
    """
    tails = recovery_weeks.values() if isinstance(recovery_weeks, dict) else [recovery_weeks]
    if any(tail is not None and tail < 0 for tail in tails):
        raise ValueError("recovery_weeks cannot be negative")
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
            tail = _tail(entry, recovery_weeks, as_of)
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


def _tail(entry: dict, recovery_weeks, as_of: date | None) -> int:
    if isinstance(recovery_weeks, dict):
        recovery_weeks = recovery_weeks.get(entry["kind"])
    if recovery_weeks is not None:
        return recovery_weeks
    return SEVERE_RECOVERY_WEEKS if severe(entry, as_of=as_of) else RECOVERY_WEEKS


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
    recovery_weeks: int | dict[str, int] | None = None,
) -> dict[str, dict[str, list[str]]]:
    """excluded_weeks for Cushing and the Gulf Coast: {location: {week: [ids]}}."""
    entries = list(entries)
    weeks = list(week_endings)
    return {
        location: excluded_weeks(entries, location, weeks, statuses=statuses, as_of=as_of,
                                 recovery_weeks=recovery_weeks)
        for location in LOCATIONS
    }


# Sensitivity checks (E2b-2d). Uniform recovery tails, shorter and longer than
# the rule. Ask Ray, 2026-12-10 (ray_08889b2383): two weeks after an
# offshore-only shut-in, four after a refinery or mixed outage, both counted
# from when operations were restored. A port closure is not offshore-only, so
# it gets four. A mixed storm has one entry per kind, so it gets the longer
# tail through its refinery entry. Cushing kinds keep the severity rule: Ask
# Ray (ray_498256a3af) advises the same 2 weeks (4 if severe) for pipelines
# into and out of Cushing alike, again as a convention to test, not a finding.
SENSITIVITY_TAILS = (1, 2, 4)
RECOVERY_BY_KIND = {"upstream": 2, "refinery": 4, "port": 4}


def sensitivity_exclusions(
    entries: Iterable[dict], week_endings: Iterable[str], *, as_of: date | None = None,
) -> dict[str, dict[str, dict[str, list[str]]]]:
    """Exclusions under each sensitivity scenario: {name: {location: {week: [ids]}}}.

      confirmed                the rule itself (confirmed entries, severity tail)
      confirmed_and_uncertain  the rule, also counting entries not yet checked
      tail_1w, tail_2w, tail_4w  confirmed entries, every event that many weeks
      by_kind                  confirmed entries, RECOVERY_BY_KIND tails
      landfall_storms          confirmed entries for a named storm that made
                               landfall (storm_landfall true) only
    """
    entries = list(entries)
    weeks = list(week_endings)
    both = ("confirmed", "uncertain")
    out = {
        "confirmed": regional_exclusions(entries, weeks, as_of=as_of),
        "confirmed_and_uncertain": regional_exclusions(entries, weeks, statuses=both, as_of=as_of),
    }
    for tail in SENSITIVITY_TAILS:
        out[f"tail_{tail}w"] = regional_exclusions(entries, weeks, as_of=as_of, recovery_weeks=tail)
    out["by_kind"] = regional_exclusions(entries, weeks, as_of=as_of, recovery_weeks=RECOVERY_BY_KIND)
    storms = [entry for entry in entries if entry.get("storm_landfall") is True]
    out["landfall_storms"] = regional_exclusions(storms, weeks, as_of=as_of)
    return out
