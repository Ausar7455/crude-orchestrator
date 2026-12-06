"""Fetch weekly US crude stocks from EIA and turn each week into an evidence record.

The number is the stock level on a Friday (series PET.WCESTUS1.W, crude oil
excluding the Strategic Petroleum Reserve, in thousand barrels). EIA publishes
that number the following Wednesday at 10:30 US Eastern, unless a holiday
moves the release. Point-in-time filters use the publication time, not the Friday.

The API key is read by the caller from the environment. It is sent on the
request and never copied onto a record.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import quote, quote_plus, urlencode
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

from steward.result import StewardResult

SERIES_ID = "PET.WCESTUS1.W"
SERIES_CODE = "WCESTUS1"
ENDPOINT = "https://api.eia.gov/v2/petroleum/stoc/wstk/data/"
EASTERN = ZoneInfo("America/New_York")

# EIA's weekly stocks route reports this code for thousand barrels.
_UNIT_BY_CODE = {"MBBL": "thousand barrels"}

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json"
_VALIDATOR = Draft202012Validator(
    json.loads(_SCHEMA_PATH.read_text()),
    format_checker=FormatChecker(),
)


class EiaError(Exception):
    """The EIA request could not be completed. The message never contains the API key."""


def source_url() -> str:
    """Public address of the series. Safe to store on a record."""
    return _url(api_key=None, length=None)


def request_url(api_key: str, length: int) -> str:
    """Request address, including the API key. Do not store this."""
    return _url(api_key=api_key, length=length)


def records_from_payload(
    payload: dict,
    *,
    retrieved_at: datetime,
    source_url: str,
    published_at_overrides: dict[str, datetime] | None = None,
) -> StewardResult:
    """Turn one EIA JSON payload into evidence records. No network call."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    if "api_key" in source_url:
        raise ValueError("source_url must not include the API key")

    data = _data_rows(payload)
    if data is None:
        return StewardResult(open_issues=["EIA response was not a list of rows"])
    if not data:
        return StewardResult(open_issues=["EIA returned no rows"])

    overrides = published_at_overrides or {}
    result = StewardResult()
    seen: set[str] = set()
    for row in data:
        record, rejection = _row_to_record(
            row,
            retrieved_at=retrieved_at,
            source_url=source_url,
            overrides=overrides,
            seen=seen,
        )
        if rejection is not None:
            result.rejected.append(rejection)
        else:
            result.records.append(record)
    return result


def fetch_weekly_crude_stocks(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], dict] | None = None,
    length: int = 1,
    published_at_overrides: dict[str, datetime] | None = None,
) -> StewardResult:
    """Download the latest weekly crude-stock rows and return evidence records.

    `length` is how many weeks to ask for, newest first. The default is the
    latest week. Pass `published_at_overrides` (Friday date -> real release
    time) when a holiday moves that week's release off Wednesday 10:30 Eastern.
    Pass `get_json` in tests so they never touch the network.
    """
    if not str(api_key).strip():
        raise EiaError("EIA_API_KEY is missing")
    if length < 1:
        raise EiaError("length must be at least 1")

    url = request_url(api_key=api_key, length=length)
    reader = get_json if get_json is not None else _default_get_json
    try:
        payload = reader(url)
    except EiaError:
        raise
    except Exception as exc:
        raise EiaError("EIA request failed: " + _redact(str(exc), api_key)) from None

    if isinstance(payload, dict) and "error" in payload:
        raise EiaError("EIA request failed: " + _redact(str(payload["error"]), api_key))

    return records_from_payload(
        payload,
        retrieved_at=retrieved_at,
        source_url=source_url(),
        published_at_overrides=published_at_overrides,
    )


def _url(api_key: str | None, length: int | None) -> str:
    pairs: list[tuple[str, str]] = [
        ("frequency", "weekly"),
        ("data[0]", "value"),
        ("facets[series][]", SERIES_CODE),
    ]
    if length is not None:
        pairs.extend(
            [
                ("sort[0][column]", "period"),
                ("sort[0][direction]", "desc"),
                ("length", str(length)),
            ]
        )
    if api_key is not None:
        pairs.append(("api_key", api_key))
    return ENDPOINT + "?" + urlencode(pairs)


def _default_get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _data_rows(payload: object) -> list | None:
    if not isinstance(payload, dict):
        return None
    response = payload.get("response")
    if not isinstance(response, dict):
        return None
    data = response.get("data")
    if not isinstance(data, list):
        return None
    return data


def _row_to_record(
    row: object,
    *,
    retrieved_at: datetime,
    source_url: str,
    overrides: dict[str, datetime],
    seen: set[str],
) -> tuple[dict | None, dict | None]:
    if not isinstance(row, dict):
        return None, {"period": None, "reason": "row is not an object"}

    period_raw = row.get("period")
    period = _parse_date(period_raw)
    if period is None:
        return None, {"period": period_raw, "reason": "period is not a YYYY-MM-DD date"}

    period_key = period.isoformat()
    if period.weekday() != 4:
        return None, {"period": period_key, "reason": "period is not a Friday"}
    if row.get("series") != SERIES_CODE:
        return None, {"period": period_key, "reason": f"series is not {SERIES_CODE}"}
    if period_key in seen:
        return None, {"period": period_key, "reason": "duplicate period"}

    value = _parse_value(row.get("value"))
    if value is None:
        return None, {"period": period_key, "reason": "missing value"}

    unit = _UNIT_BY_CODE.get(row.get("units"))
    if unit is None:
        return None, {"period": period_key, "reason": f"unexpected unit: {row.get('units')}"}

    published = _publication_time(period, overrides)
    if published.astimezone(EASTERN).date() <= period:
        return None, {
            "period": period_key,
            "reason": "published_at is not after the observation period",
        }
    if published > retrieved_at:
        return None, {"period": period_key, "reason": "value is not yet public at retrieved_at"}

    seen.add(period_key)
    record = {
        "record_id": f"ev_PET_WCESTUS1_W_{period.strftime('%Y%m%d')}_first_release",
        "source": "EIA",
        "source_url": source_url,
        "series_id": SERIES_ID,
        "observation_type": "stock",
        "value": value,
        "unit": unit,
        "geography": "US",
        "observation_period": {"start": period_key, "end": period_key},
        "published_at": _iso_z(published),
        "retrieved_at": _iso_z(retrieved_at),
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    _require_valid(record)
    return record, None


def _publication_time(period: date, overrides: dict[str, datetime]) -> datetime:
    """Wednesday 10:30 US Eastern after `period`, or the caller's holiday override."""
    stamp = overrides.get(period.isoformat())
    if stamp is None:
        wednesday = period + timedelta(days=5)
        stamp = datetime(wednesday.year, wednesday.month, wednesday.day, 10, 30, tzinfo=EASTERN)
    elif stamp.tzinfo is None:
        raise ValueError("published_at override must be timezone-aware")
    return stamp.astimezone(timezone.utc)


def _parse_date(raw: object) -> date | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_value(raw: object) -> int | float | None:
    """Return a number, or None when the cell is blank. Never turns a blank into zero."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        number = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if text == "" or text.upper() in {"NA", "N/A", "NULL", "-"}:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    if number.is_integer():
        return int(number)
    return number


def _iso_z(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_valid(record: dict) -> None:
    errors = sorted(_VALIDATOR.iter_errors(record), key=lambda item: list(item.path))
    if errors:
        raise EiaError("built record failed the evidence schema: " + errors[0].message)


def _redact(text: str, api_key: str) -> str:
    hidden = text.replace(api_key, "[redacted]")
    hidden = hidden.replace(quote_plus(api_key), "[redacted]")
    hidden = hidden.replace(quote(api_key, safe=""), "[redacted]")
    return hidden
