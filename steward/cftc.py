"""Fetch CFTC disaggregated futures positions for NYMEX WTI crude.

The report date is a Tuesday. CFTC publishes that Tuesday's positions the
following Friday at 15:30 US Eastern, unless a holiday moves the release.
Point-in-time filters use the Friday, not the Tuesday.

One report row becomes one evidence record per published position (open
interest and each trader category's long, short, and spread). Counts are
stored as CFTC printed them, in contracts. This module does not subtract
long from short.

Dataset 72hh-3qpy is Disaggregated Futures Only. Market 067651 is the
WTI-PHYSICAL contract on NYMEX, every listed month together. An app token
is optional. When one is used it stays off the stored record.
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

MARKET_CODE = "067651"
DATASET = "72hh-3qpy"
ENDPOINT = f"https://publicreporting.cftc.gov/resource/{DATASET}.json"
EASTERN = ZoneInfo("America/New_York")

# (CFTC field name, series suffix). The doubled underscores are CFTC's spelling.
POSITIONS = (
    ("open_interest_all", "OI"),
    ("prod_merc_positions_long", "PM_LONG"),
    ("prod_merc_positions_short", "PM_SHORT"),
    ("swap_positions_long_all", "SWAP_LONG"),
    ("swap__positions_short_all", "SWAP_SHORT"),
    ("swap__positions_spread_all", "SWAP_SPREAD"),
    ("m_money_positions_long_all", "MM_LONG"),
    ("m_money_positions_short_all", "MM_SHORT"),
    ("m_money_positions_spread", "MM_SPREAD"),
    ("other_rept_positions_long", "OTHER_LONG"),
    ("other_rept_positions_short", "OTHER_SHORT"),
    ("other_rept_positions_spread", "OTHER_SPREAD"),
    ("nonrept_positions_long_all", "NONREP_LONG"),
    ("nonrept_positions_short_all", "NONREP_SHORT"),
)

_CONTRACT = {"exchange": "NYMEX", "root": "CL"}

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json"
_VALIDATOR = Draft202012Validator(
    json.loads(_SCHEMA_PATH.read_text()),
    format_checker=FormatChecker(),
)


class CftcError(Exception):
    """The CFTC request could not be completed. The message never contains an app token."""


def source_url() -> str:
    """Public address of the WTI series. Safe to store on a record."""
    return _url(length=None, app_token=None)


def request_url(length: int, app_token: str | None = None) -> str:
    """Request address. An app token, when present, must not be stored."""
    return _url(length=length, app_token=app_token)


def records_from_payload(
    payload: object,
    *,
    retrieved_at: datetime,
    source_url: str,
    published_at_overrides: dict[str, datetime] | None = None,
) -> StewardResult:
    """Turn one CFTC JSON payload into evidence records. No network call."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    if "app_token" in source_url:
        raise ValueError("source_url must not include an app token")
    if not isinstance(payload, list):
        return StewardResult(open_issues=["CFTC response was not a list of rows"])
    if not payload:
        return StewardResult(open_issues=["CFTC returned no rows"])

    overrides = published_at_overrides or {}
    result = StewardResult()
    seen: set[str] = set()
    for row in payload:
        records, rejections = _row_to_records(
            row,
            retrieved_at=retrieved_at,
            source_url=source_url,
            overrides=overrides,
            seen=seen,
        )
        result.records.extend(records)
        result.rejected.extend(rejections)
    return result


def fetch_crude_oil_cot(
    *,
    retrieved_at: datetime,
    get_json: Callable[[str], object] | None = None,
    length: int = 1,
    app_token: str | None = None,
    published_at_overrides: dict[str, datetime] | None = None,
) -> StewardResult:
    """Download the latest WTI disaggregated positions and return evidence records.

    `length` is how many Tuesdays to ask for, newest first. Pass
    `published_at_overrides` (Tuesday date -> real release time) when a
    holiday moves that week's release off Friday 15:30 Eastern. Pass
    `get_json` in tests so they never touch the network. `app_token` is
    optional; leave it empty for the public feed.
    """
    if length < 1:
        raise CftcError("length must be at least 1")
    token = app_token.strip() if isinstance(app_token, str) and app_token.strip() else None

    url = request_url(length=length, app_token=token)
    reader = get_json if get_json is not None else _default_get_json
    try:
        payload = reader(url)
    except CftcError:
        raise
    except Exception as exc:
        raise CftcError("CFTC request failed: " + _redact(str(exc), token)) from None

    if isinstance(payload, dict) and "error" in payload:
        detail = payload.get("message", payload["error"])
        raise CftcError("CFTC request failed: " + _redact(str(detail), token))

    return records_from_payload(
        payload,
        retrieved_at=retrieved_at,
        source_url=source_url(),
        published_at_overrides=published_at_overrides,
    )


def _url(length: int | None, app_token: str | None) -> str:
    pairs = [("$where", f"cftc_contract_market_code='{MARKET_CODE}'")]
    if length is not None:
        pairs.extend(
            [
                ("$order", "report_date_as_yyyy_mm_dd DESC"),
                ("$limit", str(length)),
            ]
        )
    if app_token is not None:
        pairs.append(("$$app_token", app_token))
    return ENDPOINT + "?" + urlencode(pairs)


def _default_get_json(url: str) -> object:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _row_to_records(
    row: object,
    *,
    retrieved_at: datetime,
    source_url: str,
    overrides: dict[str, datetime],
    seen: set[str],
) -> tuple[list[dict], list[dict]]:
    if not isinstance(row, dict):
        return [], [{"period": None, "reason": "row is not an object"}]

    raw_date = row.get("report_date_as_yyyy_mm_dd")
    report_date = _parse_report_date(raw_date)
    if report_date is None:
        return [], [{"period": raw_date, "reason": "report date is not a YYYY-MM-DD date"}]

    period = report_date.isoformat()
    if report_date.weekday() != 1:
        return [], [{"period": period, "reason": "report date is not a Tuesday"}]
    if str(row.get("cftc_contract_market_code", "")).strip() != MARKET_CODE:
        return [], [{"period": period, "reason": f"market is not {MARKET_CODE}"}]
    if row.get("futonly_or_combined") != "FutOnly":
        return [], [{"period": period, "reason": "report is not futures-only"}]
    if period in seen:
        return [], [{"period": period, "reason": "duplicate report date"}]

    published = _publication_time(report_date, overrides)
    if published.astimezone(EASTERN).date() <= report_date:
        return [], [{"period": period, "reason": "published_at is not after the observation period"}]
    if published > retrieved_at:
        return [], [{"period": period, "reason": "value is not yet public at retrieved_at"}]

    seen.add(period)
    records = []
    rejected = []
    for field_name, suffix in POSITIONS:
        value = _parse_value(row.get(field_name))
        if value is None:
            rejected.append({"period": period, "reason": f"missing value: {field_name}"})
            continue
        record = {
            "record_id": f"ev_CFTC_{MARKET_CODE}_{suffix}_{report_date.strftime('%Y%m%d')}_first_release",
            "source": "CFTC",
            "source_url": source_url,
            "series_id": f"CFTC.DISAGG.FUT.{MARKET_CODE}.{suffix}",
            "observation_type": "position",
            "value": value,
            "unit": "contracts",
            "geography": "US",
            "observation_period": {"start": period, "end": period},
            "published_at": _iso_z(published),
            "retrieved_at": _iso_z(retrieved_at),
            "vintage": "first_release",
            "quality_flags": ["ok"],
            "contract": dict(_CONTRACT),
        }
        _require_valid(record)
        records.append(record)
    return records, rejected


def _publication_time(report_date: date, overrides: dict[str, datetime]) -> datetime:
    """Friday 15:30 US Eastern after `report_date`, or the caller's holiday override."""
    stamp = overrides.get(report_date.isoformat())
    if stamp is None:
        friday = report_date + timedelta(days=3)
        stamp = datetime(friday.year, friday.month, friday.day, 15, 30, tzinfo=EASTERN)
    elif stamp.tzinfo is None:
        raise ValueError("published_at override must be timezone-aware")
    return stamp.astimezone(timezone.utc)


def _parse_report_date(raw: object) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").date()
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
        raise CftcError("built record failed the evidence schema: " + errors[0].message)


def _redact(text: str, app_token: str | None) -> str:
    if not app_token:
        return text
    hidden = text.replace(app_token, "[redacted]")
    hidden = hidden.replace(quote_plus(app_token), "[redacted]")
    hidden = hidden.replace(quote(app_token, safe=""), "[redacted]")
    return hidden
