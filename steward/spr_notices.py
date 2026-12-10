"""Read DOE Strategic Petroleum Reserve notices that the owner typed in.

DOE publishes no feed of SPR sales, exchanges or loans: the notices are web
pages and documents. So the owner copies each official notice into
config/spr_notices.yaml, and this steward checks every entry and turns it into:

- one evidence record: the volume in thousand barrels, over the delivery
  window, published at the announcement (the first history entry);
- one event-ledger entry (instrument spr_release) with the dated status history.

Nothing here touches the network. The file is data, never instructions.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker

ACTIONS = ("sale", "exchange", "loan")
OFFICIAL_HOSTS = ("www.energy.gov", "energy.gov", "www.spr.doe.gov", "spr.doe.gov")
STATUSES = ("proposed", "enacted", "effective", "enforced", "amended", "suspended", "revoked")
# Why DOE released the oil. A mandated sale is known years ahead; an emergency one is not.
AUTHORITIES = ("congressional_mandate", "emergency", "other", "unknown")
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")

_CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((_CONTRACTS / name).read_text())
    return Draft202012Validator(schema, format_checker=FormatChecker())


_EVIDENCE = _validator("evidence_record.schema.json")
_EVENT = _validator("event.schema.json")


@dataclass
class NoticeResult:
    """Evidence records and events that passed, notices that did not, and warnings."""

    records: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # reported, but never stop a run


class _Bad(Exception):
    pass


def load_spr_notices(path: Path | str, *, retrieved_at: datetime) -> NoticeResult:
    """Check every notice in the file. A missing file means no notices."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    result = NoticeResult()
    file = Path(path)
    if not file.is_file():
        return result
    document = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    notices = document.get("notices", []) if isinstance(document, dict) else None
    if notices is None:
        notices = []
    if not isinstance(notices, list):
        result.rejected.append({"notice": None, "reason": "notices must be a list"})
        return result

    seen: set[str] = set()
    for notice in notices:
        name = notice.get("event_id") if isinstance(notice, dict) else None
        if name in seen:
            result.rejected.append({"notice": name, "reason": "event_id appears twice in the file"})
            continue
        try:
            record, event = _build(notice, retrieved_at)
        except _Bad as exc:
            result.rejected.append({"notice": name, "reason": str(exc)})
            continue
        seen.add(name)
        result.records.append(record)
        result.events.append(event)
    return result


def _build(notice: object, retrieved_at: datetime) -> tuple[dict, dict]:
    if not isinstance(notice, dict):
        raise _Bad("a notice must be a set of fields")
    event_id = notice.get("event_id")
    if not isinstance(event_id, str) or not event_id.startswith("evt_"):
        raise _Bad("event_id must look like evt_2026_101")
    title = notice.get("title")
    if not isinstance(title, str) or not title.strip():
        raise _Bad("title is required")

    action = notice.get("action")
    if action not in ACTIONS:
        raise _Bad(f"action must be one of {', '.join(ACTIONS)} (got {action!r})")

    volume = notice.get("volume_kbbl")
    if isinstance(volume, bool) or not isinstance(volume, (int, float)) or volume <= 0:
        raise _Bad("volume_kbbl must be a positive number of thousand barrels")

    start = _day(notice.get("delivery_start"), "delivery_start")
    end = _day(notice.get("delivery_end"), "delivery_end")
    if end < start:
        raise _Bad("delivery_end is before delivery_start")

    url = notice.get("source_url")
    parts = urlsplit(url) if isinstance(url, str) else None
    if parts is None or parts.scheme != "https":
        raise _Bad("source_url must be an https link")
    if parts.hostname not in OFFICIAL_HOSTS:
        raise _Bad("source_url must be on energy.gov or spr.doe.gov")

    terms = _terms(notice, action)
    history = _history(notice.get("history"))
    record_id = "ev_DOE_SPR_" + event_id[len("evt_"):]
    announced = _iso_z(history[0][0])

    record = {
        "record_id": record_id,
        "source": "DOE",
        "source_url": url,
        "series_id": f"DOE.SPR.{action.upper()}",
        "observation_type": "quantity",
        "value": volume,
        "unit": "thousand barrels",
        "geography": "US",
        "observation_period": {"start": start.isoformat(), "end": end.isoformat()},
        "published_at": announced,
        "retrieved_at": _iso_z(retrieved_at),
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    event = {
        "event_id": event_id,
        "title": title.strip(),
        "jurisdictions": ["US"],
        "entities": ["US Department of Energy"],
        "instrument": "spr_release",
        "status": history[-1][1],
        "announced_at": announced,
        "effective_at": f"{start.isoformat()}T00:00:00Z",
        "enforcement": "unknown",
        "covered": ["US crude oil"],
        # A release adds barrels; nothing is lost or held back.
        "disruption_type": "none",
        "expected_lags": {"delivery_window": f"{start.isoformat()} to {end.isoformat()}"},
        "primary_sources": [record_id],
        "spr_terms": terms,
        "history": [
            {"at": _iso_z(at), "status": status, "source_record": record_id} for at, status in history
        ],
    }
    for document, validator, kind in ((record, _EVIDENCE, "evidence record"), (event, _EVENT, "event")):
        errors = list(validator.iter_errors(document))
        if errors:
            raise _Bad(f"built {kind} failed its schema: {errors[0].message}")
    return record, event


def _terms(notice: dict, action: str) -> dict:
    """The release type, the authority and, for an exchange or loan, the return months."""
    authority = notice.get("authority", "unknown")
    if authority not in AUTHORITIES:
        raise _Bad(f"authority must be one of {', '.join(AUTHORITIES)} (got {authority!r})")
    start, end = notice.get("return_start"), notice.get("return_end")
    if (start is not None or end is not None) and action == "sale":
        raise _Bad("return_start and return_end are for only an exchange or loan")
    for name, value in (("return_start", start), ("return_end", end)):
        if value is not None and not (isinstance(value, str) and _MONTH.fullmatch(value)):
            raise _Bad(f"{name} must be a month like 2027-04")
    if start is not None and end is not None and end < start:
        raise _Bad("return_end is before return_start")
    return {
        "release_type": action,
        "authority": authority,
        "earliest_return_month": start,
        "latest_return_month": end,
    }


def _history(raw: object) -> list[tuple[datetime, str]]:
    if not isinstance(raw, list) or not raw:
        raise _Bad("history needs at least one dated status")
    entries = []
    for item in raw:
        if not isinstance(item, dict):
            raise _Bad("each history entry needs at and status")
        status = item.get("status")
        if status == "rumored":
            raise _Bad("an official notice cannot be rumored")
        if status not in STATUSES:
            raise _Bad(f"status must be one of {', '.join(STATUSES)} (got {status!r})")
        entries.append((_moment(item.get("at")), status))
    if any(later[0] < earlier[0] for earlier, later in zip(entries, entries[1:])):
        raise _Bad("history entries must be in date order, oldest first")
    return entries


def _day(raw: object, name: str) -> date:
    if isinstance(raw, datetime):
        raise _Bad(f"{name} must be a date like 2026-12-01")
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        raise _Bad(f"{name} must be a date like 2026-12-01") from None


def _moment(raw: object) -> datetime:
    if isinstance(raw, datetime):
        moment = raw
    else:
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            raise _Bad(f"history time {raw!r} is not a date and time") from None
    if moment.tzinfo is None:
        raise _Bad(f"history time {raw!r} needs a timezone, e.g. 2026-11-15T20:00:00Z")
    return moment


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
