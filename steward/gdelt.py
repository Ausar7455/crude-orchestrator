"""Daily news volume for a short list of crude-oil terms, from the free GDELT DOC 2.0 API.

The value is the share of all news articles GDELT monitored that day that matched
the query (a percentage), not an article count. It is context for the challenger:
news volume often lags prices on fast moves, so it is never a trade trigger.

Point in time: a day's value is treated as public one hour after that UTC day
ends. GDELT can adjust its totals later, so these are estimates.

The API needs no key and is rate-limited. Calls are made one at a time, slowly,
through core.gateway (source id gdelt_doc), with backoff on HTTP 429.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from jsonschema import Draft202012Validator, FormatChecker

from steward.result import StewardResult

SOURCE_ID = "gdelt_doc"
ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
UNIT = "percent of monitored news articles"
PAUSE_SECONDS = 6           # GDELT asks for no more than one request every 5 seconds
BACKOFF_SECONDS = (15, 30, 60)
MIN_DAYS = 8                # over one week -> daily resolution

TERMS = {
    "red_sea_shipping": '"Red Sea" shipping',
    "houthi": "Houthi",
    "strait_of_hormuz": '"Strait of Hormuz"',
    "opec_cut": '"OPEC" (cut OR cuts)',
    "refinery_outage": '"refinery outage"',
}

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json"
_VALIDATOR = Draft202012Validator(json.loads(_SCHEMA_PATH.read_text()), format_checker=FormatChecker())


class GdeltError(Exception):
    pass


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y%m%d%H%M%S")


def request_url(query: str, *, end: datetime, days: int = 14) -> str:
    """Daily timeline for the `days` full UTC days before `end`.

    GDELT only returns one point per day for windows longer than a week; shorter
    windows come back in 15-minute or hourly steps, so they are refused.
    """
    if days < MIN_DAYS:
        raise GdeltError(f"days must be at least {MIN_DAYS} so GDELT returns daily steps")
    day_end = end.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = day_end - timedelta(days=days)
    return ENDPOINT + "?" + urlencode({
        "query": query, "mode": "timelinevol", "format": "json",
        "startdatetime": _stamp(start), "enddatetime": _stamp(day_end),
    })


def records_from_payload(payload, *, term_id: str, query: str, retrieved_at: datetime) -> StewardResult:
    """Turn one timeline payload into evidence records for completed UTC days. No network call."""
    try:
        points = payload["timeline"][0]["data"]
        if not isinstance(points, list):
            raise TypeError
    except (KeyError, IndexError, TypeError):
        return StewardResult(open_issues=[f"GDELT {term_id}: response had no timeline"])
    today = retrieved_at.astimezone(timezone.utc).date()
    result = StewardResult()
    for point in points:
        raw_date = point.get("date") if isinstance(point, dict) else None
        try:
            stamp = str(raw_date)
            day = datetime.strptime(stamp[:8], "%Y%m%d").date()
            value = float(point["value"])
        except (ValueError, TypeError, KeyError):
            result.rejected.append({"term": term_id, "point": point, "reason": "bad date or value"})
            continue
        if len(stamp) > 8 and stamp[8:].strip("TZ") not in ("", "000000"):
            result.rejected.append({"term": term_id, "point": point, "reason": "not a daily point"})
            continue
        if day >= today:
            continue  # the day is not over yet
        record = _record(day, value, term_id, query, retrieved_at)
        if record["published_at"] > record["retrieved_at"]:
            continue  # not public yet at retrieval time
        errors = list(_VALIDATOR.iter_errors(record))
        if errors:
            result.rejected.append({"term": term_id, "point": point, "reason": errors[0].message})
        else:
            result.records.append(record)
    return result


def _record(day: date, value: float, term_id: str, query: str, retrieved_at: datetime) -> dict:
    published = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1, hours=1)
    return {
        "record_id": f"ev_gdelt_{term_id}_{day:%Y%m%d}",
        "source": "GDELT",
        "source_url": ENDPOINT,
        "series_id": f"GDELT.DOC.TIMELINEVOL.{term_id}",
        "observation_type": "estimate",
        "value": value,
        "unit": UNIT,
        "geography": "global news",
        "observation_period": {"start": day.isoformat(), "end": day.isoformat()},
        "published_at": published.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieved_at": retrieved_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "vintage": "first_release",
        "transformations": [f"query={query}", "mode=timelinevol", "daily resolution"],
        "quality_flags": ["ok"],
    }


def _default_get_json(url: str):
    # All network traffic goes through the security gateway (AGENTS.md rule 8).
    from core.gateway import default_gateway

    return default_gateway().fetch_json(SOURCE_ID, url)


def fetch_news_volume(
    *,
    retrieved_at: datetime,
    get_json: Callable[[str], object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    terms: dict[str, str] | None = None,
    days: int = 14,
    max_retries: int = 3,
) -> StewardResult:
    """Fetch each term's daily volume, one slow call at a time. Problems become open_issues."""
    if retrieved_at.tzinfo is None:
        raise GdeltError("retrieved_at must be timezone-aware")
    reader = get_json or _default_get_json
    terms = TERMS if terms is None else terms
    result = StewardResult()
    for i, (term_id, query) in enumerate(terms.items()):
        if i:
            sleep(PAUSE_SECONDS)
        url = request_url(query, end=retrieved_at, days=days)
        payload, attempt = None, 0
        while True:
            try:
                payload = reader(url)
                break
            except Exception as exc:  # gateway errors are already redacted; GDELT has no key
                message = f"{type(exc).__name__}: {exc}"
                if "429" in message and attempt < max_retries:
                    sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
                    attempt += 1
                    continue
                result.open_issues.append(f"GDELT {term_id}: {message}")
                break
        if payload is None:
            continue
        part = records_from_payload(payload, term_id=term_id, query=query, retrieved_at=retrieved_at)
        result.records.extend(part.records)
        result.rejected.extend(part.rejected)
        result.open_issues.extend(part.open_issues)
    return result
