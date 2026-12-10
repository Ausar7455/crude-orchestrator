"""Read the weekly API and consensus figures that the owner typed in.

Two numbers matter before EIA's Wednesday crude report, and neither has a free
data feed:

- api: the American Petroleum Institute's weekly crude stock change (Tuesday,
  about 4:30 pm US Eastern). API sells the data itself only through paid vendors.
- consensus: the analysts' average forecast for EIA's crude stock change.

Free calendar pages show both, so the owner copies them into
config/weekly_estimates.yaml, usually with `python -m run.enter_estimates`.
This steward checks each entry and turns it into one evidence record in
thousand barrels. The time the owner typed it is its publication time: it is
the only moment we can prove the number was known, so a run never sees it earlier.

Nothing here touches the network. The file is data, never instructions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker

FRIDAY = 4  # date.weekday(): Monday is 0
LARGEST_MBBL = 50  # no weekly US crude stock change has come close; bigger is a typo

# Each figure: (record id prefix, source, series id).
FIGURES = {
    "api": ("ev_API_WSR_CRUDE_", "API", "API.WSR.CRUDE_STOCK_CHANGE"),
    "consensus": ("ev_CONSENSUS_EIA_CRUDE_", "Consensus", "CONSENSUS.PET.WCESTUS1.W.CHANGE"),
}

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json").read_text()
)
_EVIDENCE = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())


@dataclass
class EstimateResult:
    """Evidence records that passed and entries that did not."""

    records: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)


class BadEntry(Exception):
    pass


def entry_name(entry: object) -> str:
    """How an entry is named in messages, e.g. '2026-12-11 api'."""
    if not isinstance(entry, dict):
        return "an entry"
    return f"{entry.get('week_ending')} {entry.get('figure')}"


def read_entries(path: Path | str) -> list:
    """The raw entries in the file. A missing or empty file has none."""
    file = Path(path)
    if not file.is_file():
        return []
    document = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    entries = document.get("estimates") if isinstance(document, dict) else None
    return entries or []


def load_weekly_estimates(path: Path | str, *, retrieved_at: datetime) -> EstimateResult:
    """Check every entry in the file and build its evidence record."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    result = EstimateResult()
    entries = read_entries(path)
    if not isinstance(entries, list):
        result.rejected.append({"entry": "the file", "reason": "estimates must be a list"})
        return result
    seen: set[str] = set()
    for entry in entries:
        name = entry_name(entry)
        try:
            record = build_record(entry, retrieved_at)
        except BadEntry as exc:
            result.rejected.append({"entry": name, "reason": str(exc)})
            continue
        if record["record_id"] in seen:
            result.rejected.append({"entry": name, "reason": "this figure is already in the file for that week"})
            continue
        seen.add(record["record_id"])
        result.records.append(record)
    return result


def build_record(entry: object, retrieved_at: datetime) -> dict:
    """One checked entry as an evidence record. Raises BadEntry with the reason."""
    if not isinstance(entry, dict):
        raise BadEntry("an entry must be a set of fields")
    week = _week(entry.get("week_ending"))
    figure = entry.get("figure")
    if figure not in FIGURES:
        raise BadEntry(f"figure must be one of {', '.join(FIGURES)} (got {figure!r})")
    change = entry.get("change_mbbl")
    if isinstance(change, bool) or not isinstance(change, (int, float)):
        raise BadEntry("change_mbbl must be a number of million barrels, like -2.1")
    if abs(change) > LARGEST_MBBL:
        raise BadEntry(f"change_mbbl {change} is larger than {LARGEST_MBBL} million barrels; check the decimal point")
    entered = _moment(entry.get("entered_at"))
    if entered > retrieved_at:
        raise BadEntry("entered_at is in the future")
    url = entry.get("source_url")
    if not isinstance(url, str) or urlsplit(url).scheme != "https":
        raise BadEntry("source_url must be an https link to the page the number came from")

    prefix, source, series = FIGURES[figure]
    record = {
        "record_id": prefix + week.strftime("%Y%m%d"),
        "source": source,
        "source_url": url,
        "series_id": series,
        "observation_type": "estimate",
        "value": round(change * 1000),
        "unit": "thousand barrels",
        "geography": "US",
        "observation_period": {"start": (week - timedelta(days=6)).isoformat(), "end": week.isoformat()},
        "published_at": _iso_z(entered),
        "retrieved_at": _iso_z(retrieved_at),
        "vintage": "first_release",
        "transformations": ["typed in by the owner from source_url", "million barrels x 1000"],
        "quality_flags": ["unit_converted"],
    }
    errors = list(_EVIDENCE.iter_errors(record))
    if errors:
        raise BadEntry(f"built record failed its schema: {errors[0].message}")
    return record


def _week(raw: object) -> date:
    if isinstance(raw, datetime):
        raise BadEntry("week_ending must be a date like 2026-12-11")
    if not isinstance(raw, date):
        try:
            raw = date.fromisoformat(str(raw))
        except ValueError:
            raise BadEntry("week_ending must be a date like 2026-12-11") from None
    if raw.weekday() != FRIDAY:
        raise BadEntry(f"week_ending {raw} is not a Friday; EIA and API weeks end on Friday")
    return raw


def _moment(raw: object) -> datetime:
    if isinstance(raw, datetime):
        moment = raw
    else:
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            raise BadEntry(f"entered_at {raw!r} is not a date and time") from None
    if moment.tzinfo is None:
        raise BadEntry(f"entered_at {raw!r} needs a timezone, e.g. 2026-12-15T22:05:00Z")
    return moment


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
