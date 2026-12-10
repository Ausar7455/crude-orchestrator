"""Fetch weekly US crude data from EIA and turn each value into an evidence record.

Stocks: the level on a Friday (series PET.WCESTUS1.W, crude oil excluding the
Strategic Petroleum Reserve, in thousand barrels).

Weekly balance (fetch_weekly_crude_balance): those stocks plus the flows that
move them, each an average for the week ending that Friday, in thousand
barrels per day: field production (WCRFPUS2), imports (WCRIMUS2), exports
(WCREXUS2) and refiner net input of crude, i.e. refinery runs (WCRRIUS2).
Also the Strategic Petroleum Reserve level (WCSSTUS1, thousand barrels): an SPR
release adds barrels the flows above do not count. And four regional series
that show where SPR barrels go: crude stocks at Cushing, Oklahoma, the WTI
delivery point (W_EPC0_SAX_YCUOK_MBBL) and on the Gulf Coast, PADD 3
(WCESTP31), both excluding the SPR, plus PADD 3 commercial crude imports
(WCEIMP32) and refiner net input of crude (WCRRIP32).

All of these come out in the same Weekly Petroleum Status Report, the following
Wednesday at 10:30 US Eastern, unless a holiday moves the release.
Point-in-time filters use the publication time, not the Friday.

The API key is read by the caller from the environment. It is sent on the
request and never copied onto a record.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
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

# EIA's weekly supply route: stocks and flows in one request.
BALANCE_ENDPOINT = "https://api.eia.gov/v2/petroleum/sum/sndw/data/"
# Eight weeks: the prior stock levels for week-on-week changes, and an SPR
# level from before a recent release's delivery window (spr_delivery_pace).
BALANCE_WEEKS = 8


@dataclass(frozen=True)
class Series:
    code: str
    observation_type: str
    eia_units: str  # the unit code EIA reports on each row
    unit: str  # the unit written on the evidence record
    geography: str = "US"


SERIES = {
    "WCESTUS1": Series("WCESTUS1", "stock", "MBBL", "thousand barrels"),
    "WCRFPUS2": Series("WCRFPUS2", "flow", "MBBL/D", "thousand b/d"),
    "WCRIMUS2": Series("WCRIMUS2", "flow", "MBBL/D", "thousand b/d"),
    "WCREXUS2": Series("WCREXUS2", "flow", "MBBL/D", "thousand b/d"),
    "WCRRIUS2": Series("WCRRIUS2", "flow", "MBBL/D", "thousand b/d"),
    "WCSSTUS1": Series("WCSSTUS1", "stock", "MBBL", "thousand barrels"),
    "W_EPC0_SAX_YCUOK_MBBL": Series("W_EPC0_SAX_YCUOK_MBBL", "stock", "MBBL", "thousand barrels", "Cushing, OK"),
    "WCESTP31": Series("WCESTP31", "stock", "MBBL", "thousand barrels", "PADD 3"),
    "WCEIMP32": Series("WCEIMP32", "flow", "MBBL/D", "thousand b/d", "PADD 3"),
    "WCRRIP32": Series("WCRRIP32", "flow", "MBBL/D", "thousand b/d", "PADD 3"),
}
BALANCE_SERIES = (
    "WCESTUS1", "WCRFPUS2", "WCRIMUS2", "WCREXUS2", "WCRRIUS2", "WCSSTUS1",
    "W_EPC0_SAX_YCUOK_MBBL", "WCESTP31", "WCEIMP32", "WCRRIP32",
)
_STOCKS_ONLY = {SERIES_CODE: SERIES[SERIES_CODE]}
_BALANCE = {code: SERIES[code] for code in BALANCE_SERIES}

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
    series: dict[str, Series] | None = None,
) -> StewardResult:
    """Turn one EIA JSON payload into evidence records. No network call.

    `series` lists the series a row may belong to. The default is stocks only.
    With more than one series, each rejection reason starts with the series code.
    """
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
    allowed = series if series is not None else _STOCKS_ONLY
    result = StewardResult()
    seen: set[tuple[str, str]] = set()
    for row in data:
        record, rejection = _row_to_record(
            row,
            retrieved_at=retrieved_at,
            source_url=source_url,
            overrides=overrides,
            seen=seen,
            allowed=allowed,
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

    payload = _read(request_url(api_key=api_key, length=length), api_key, get_json)
    return records_from_payload(
        payload,
        retrieved_at=retrieved_at,
        source_url=source_url(),
        published_at_overrides=published_at_overrides,
    )


def balance_source_url() -> str:
    """Public address of the weekly balance request. Safe to store on a record."""
    return _url(api_key=None, length=None, endpoint=BALANCE_ENDPOINT, codes=BALANCE_SERIES)


def fetch_weekly_crude_balance(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], dict] | None = None,
    weeks: int = BALANCE_WEEKS,
    published_at_overrides: dict[str, datetime] | None = None,
) -> StewardResult:
    """Download the weekly balance and the Cushing and Gulf Coast series.

    One request returns every series in BALANCE_SERIES. `weeks` is how many weeks to ask for,
    newest first; the default of eight brings the prior weeks' stock levels, so
    a week-on-week change can be computed in core/, and an SPR level from before
    a recent release's delivery window. Holiday overrides work as in
    fetch_weekly_crude_stocks and apply to every series that week.
    """
    if not str(api_key).strip():
        raise EiaError("EIA_API_KEY is missing")
    if weeks < 1:
        raise EiaError("weeks must be at least 1")

    url = _url(
        api_key=api_key,
        length=weeks * len(BALANCE_SERIES),
        endpoint=BALANCE_ENDPOINT,
        codes=BALANCE_SERIES,
    )
    payload = _read(url, api_key, get_json)
    return records_from_payload(
        payload,
        retrieved_at=retrieved_at,
        source_url=balance_source_url(),
        published_at_overrides=published_at_overrides,
        series=_BALANCE,
    )


# --- Regional history (backfill) ------------------------------------------------
#
# Years of Cushing and Gulf Coast weekly figures, so core/ can compare this week
# with the same weeks in past years. These come from today's EIA data, not from
# what EIA first printed: weekly values are rarely revised, so published_at stays
# the usual Wednesday 10:30 Eastern after each Friday, and the record says
# "latest_at_retrieval" as its vintage and ends in "_backfill" so nobody mistakes
# it for a first release. History records are for core/; the weekly run leaves
# them out of the evidence it sends to the models.

HISTORY_SERIES = ("W_EPC0_SAX_YCUOK_MBBL", "WCESTP31", "WCEIMP32", "WCRRIP32")
HISTORY_VINTAGE = "latest_at_retrieval"
# EIA's API returns at most 5000 rows per request.
EIA_MAX_ROWS = 5000
_HISTORY = {code: SERIES[code] for code in HISTORY_SERIES}


def history_source_url() -> str:
    """Public address of the history request. Safe to store on a record."""
    return _url(api_key=None, length=None, endpoint=BALANCE_ENDPOINT, codes=HISTORY_SERIES)


def fetch_regional_history(
    *,
    api_key: str,
    retrieved_at: datetime,
    start: date,
    end: date,
    get_json: Callable[[str], dict] | None = None,
) -> StewardResult:
    """Download every week from `start` to `end` of the four regional series.

    One request. A range that could need more than EIA's 5000-row limit is
    refused (about 24 years); if EIA still reports more rows than it sent,
    that goes in open_issues.
    """
    if not str(api_key).strip():
        raise EiaError("EIA_API_KEY is missing")
    if start >= end:
        raise EiaError("start must be before end")
    weeks = (end - start).days // 7 + 1
    if weeks * len(HISTORY_SERIES) > EIA_MAX_ROWS:
        raise EiaError(f"that range needs more than {EIA_MAX_ROWS} rows, EIA's limit for one request")

    url = _url(
        api_key=api_key,
        length=EIA_MAX_ROWS,
        endpoint=BALANCE_ENDPOINT,
        codes=HISTORY_SERIES,
        start=start,
        end=end,
    )
    payload = _read(url, api_key, get_json)
    result = records_from_payload(
        payload,
        retrieved_at=retrieved_at,
        source_url=history_source_url(),
        series=_HISTORY,
    )
    result.records = [_as_history(record) for record in result.records]

    total = _parse_value((payload.get("response") or {}).get("total")) if isinstance(payload, dict) else None
    sent = len(_data_rows(payload) or [])
    if total is not None and total > sent:
        result.open_issues.append(f"EIA has {total} history rows but sent {sent}; ask for a shorter range")
    return result


def _as_history(record: dict) -> dict:
    """Relabel a first-release record as history taken from today's EIA data."""
    history = dict(record)
    history["record_id"] = record["record_id"].removesuffix("_first_release") + "_backfill"
    history["vintage"] = HISTORY_VINTAGE
    _require_valid(history)
    return history


def _read(url: str, api_key: str, get_json: Callable[[str], dict] | None) -> dict:
    """Fetch one URL. Any error message has the key removed."""
    reader = get_json if get_json is not None else _default_get_json
    try:
        payload = reader(url)
    except EiaError:
        raise
    except Exception as exc:
        raise EiaError("EIA request failed: " + _redact(str(exc), api_key)) from None
    if isinstance(payload, dict) and "error" in payload:
        raise EiaError("EIA request failed: " + _redact(str(payload["error"]), api_key))
    return payload


def _url(
    api_key: str | None,
    length: int | None,
    endpoint: str = ENDPOINT,
    codes: tuple[str, ...] = (SERIES_CODE,),
    start: date | None = None,
    end: date | None = None,
) -> str:
    pairs: list[tuple[str, str]] = [
        ("frequency", "weekly"),
        ("data[0]", "value"),
    ]
    pairs.extend(("facets[series][]", code) for code in codes)
    if start is not None:
        pairs.append(("start", start.isoformat()))
    if end is not None:
        pairs.append(("end", end.isoformat()))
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
    return endpoint + "?" + urlencode(pairs)


def _default_get_json(url: str) -> dict:
    # All network traffic goes through the security gateway (AGENTS.md rule 8).
    from core.gateway import default_gateway

    return default_gateway().fetch_json("eia_api", url)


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
    seen: set[tuple[str, str]],
    allowed: dict[str, Series],
) -> tuple[dict | None, dict | None]:
    if not isinstance(row, dict):
        return None, {"period": None, "reason": "row is not an object"}

    period_raw = row.get("period")
    period = _parse_date(period_raw)
    if period is None:
        return None, {"period": period_raw, "reason": "period is not a YYYY-MM-DD date"}

    period_key = period.isoformat()
    code = row.get("series")
    # With one series the reason is plain; with several it names the series.
    label = f"{code}: " if len(allowed) > 1 else ""

    def refuse(reason: str) -> tuple[None, dict]:
        return None, {"period": period_key, "reason": label + reason}

    if period.weekday() != 4:
        return refuse("period is not a Friday")
    series = allowed.get(code)
    if series is None:
        if len(allowed) == 1:
            return refuse(f"series is not {next(iter(allowed))}")
        return refuse("series is not in the weekly balance")
    if (code, period_key) in seen:
        return refuse("duplicate period")

    value = _parse_value(row.get("value"))
    if value is None:
        return refuse("missing value")

    if row.get("units") != series.eia_units:
        return refuse(f"unexpected unit: {row.get('units')}")

    published = _publication_time(period, overrides)
    if published.astimezone(EASTERN).date() <= period:
        return refuse("published_at is not after the observation period")
    if published > retrieved_at:
        return refuse("value is not yet public at retrieved_at")

    seen.add((code, period_key))
    record = {
        "record_id": f"ev_PET_{code}_W_{period.strftime('%Y%m%d')}_first_release",
        "source": "EIA",
        "source_url": source_url,
        "series_id": f"PET.{code}.W",
        "observation_type": series.observation_type,
        "value": value,
        "unit": series.unit,
        "geography": series.geography,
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


# --- Daily spot prices --------------------------------------------------------
#
# WTI at Cushing (RWTC) and Brent (RBRTE), in US dollars per barrel, one value
# per trading day. EIA's NYMEX futures series (RCLC1-4) ended on 2024-04-05, so
# there is no futures curve from EIA; spot gives the Brent-WTI spread and the
# price trend.
#
# EIA posts these a few days late and we could not confirm its schedule. So
# published_at is the time we fetched the value: the one time we know it was
# public. The store keeps the first record for an id, so that stays "first seen".

SPOT_ENDPOINT = "https://api.eia.gov/v2/petroleum/pri/spt/data/"
SPOT_DAYS = 10
SPOT_SERIES = ("RWTC", "RBRTE")
_SPOT_GEOGRAPHY = {"RWTC": "Cushing, OK", "RBRTE": "Europe (Brent)"}
_SPOT_UNITS = "$/BBL"


def spot_source_url() -> str:
    """Public address of the spot price request. Safe to store on a record."""
    return _spot_url(api_key=None, length=None)


def fetch_daily_spot_prices(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], dict] | None = None,
    days: int = SPOT_DAYS,
) -> StewardResult:
    """Download WTI and Brent spot prices for the latest trading days."""
    if not str(api_key).strip():
        raise EiaError("EIA_API_KEY is missing")
    if days < 1:
        raise EiaError("days must be at least 1")
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")

    payload = _read(_spot_url(api_key=api_key, length=days * len(SPOT_SERIES)), api_key, get_json)
    data = _data_rows(payload)
    if data is None:
        return StewardResult(open_issues=["EIA spot response was not a list of rows"])
    if not data:
        return StewardResult(open_issues=["EIA spot returned no rows"])

    result = StewardResult()
    seen: set[tuple[str, str]] = set()
    for row in data:
        record, rejection = _spot_row_to_record(row, retrieved_at=retrieved_at, seen=seen)
        if rejection is not None:
            result.rejected.append(rejection)
        else:
            result.records.append(record)
    return result


def fetch_eia_evidence(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], dict] | None = None,
) -> StewardResult:
    """Everything `python -m run` takes from EIA: the weekly balance, daily spot
    prices and monthly transfers to crude oil supply."""
    parts = [
        fetch_weekly_crude_balance(api_key=api_key, retrieved_at=retrieved_at, get_json=get_json),
        fetch_daily_spot_prices(api_key=api_key, retrieved_at=retrieved_at, get_json=get_json),
        fetch_monthly_crude_transfers(api_key=api_key, retrieved_at=retrieved_at, get_json=get_json),
    ]
    return StewardResult(
        records=[r for part in parts for r in part.records],
        rejected=[r for part in parts for r in part.rejected],
        open_issues=[i for part in parts for i in part.open_issues],
    )


# --- Monthly transfers to crude oil supply ---------------------------------------
#
# EIA's weekly balance (Table 1 of the Weekly Petroleum Status Report) closes
# with two lines its API does not carry weekly: "transfers to crude oil supply"
# and the "adjustment". The monthly transfers, crude side, are in the API about
# two months late; core/ uses the latest month as a baseline for the weekly
# line. EIA's monthly schedule was not confirmed, so, as for spot prices,
# published_at is the time we first fetched the value.

TRANSFERS_ENDPOINT = "https://api.eia.gov/v2/petroleum/sum/snd/data/"
TRANSFERS_SERIES = "M_EPC0_TVP_NUS_MBBLD"
TRANSFERS_MONTHS = 3


def transfers_source_url() -> str:
    """Public address of the transfers request. Safe to store on a record."""
    return _transfers_url(api_key=None, length=None)


def fetch_monthly_crude_transfers(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], dict] | None = None,
    months: int = TRANSFERS_MONTHS,
) -> StewardResult:
    """Download the latest months of US transfers to crude oil supply, thousand b/d."""
    if not str(api_key).strip():
        raise EiaError("EIA_API_KEY is missing")
    if months < 1:
        raise EiaError("months must be at least 1")
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")

    data = _data_rows(_read(_transfers_url(api_key=api_key, length=months), api_key, get_json))
    if data is None:
        return StewardResult(open_issues=["EIA transfers response was not a list of rows"])
    if not data:
        return StewardResult(open_issues=["EIA transfers returned no rows"])

    result = StewardResult()
    seen: set[str] = set()
    for row in data:
        record, rejection = _transfers_row_to_record(row, retrieved_at=retrieved_at, seen=seen)
        if rejection is not None:
            result.rejected.append(rejection)
        else:
            result.records.append(record)
    return result


def _transfers_row_to_record(
    row: object, *, retrieved_at: datetime, seen: set[str]
) -> tuple[dict | None, dict | None]:
    if not isinstance(row, dict):
        return None, {"period": None, "reason": "row is not an object"}
    period_raw = row.get("period")
    first_day = _parse_month(period_raw)
    if first_day is None:
        return None, {"period": period_raw, "reason": f"{TRANSFERS_SERIES}: period is not a YYYY-MM month"}
    month = first_day.strftime("%Y-%m")

    def refuse(reason: str) -> tuple[None, dict]:
        return None, {"period": month, "reason": f"{TRANSFERS_SERIES}: {reason}"}

    if row.get("series") != TRANSFERS_SERIES:
        return refuse(f"series is not {TRANSFERS_SERIES}")
    next_month = (first_day.replace(day=28) + timedelta(days=4)).replace(day=1)
    last_day = next_month - timedelta(days=1)
    if last_day >= retrieved_at.astimezone(EASTERN).date():
        return refuse("month is not over at retrieved_at")
    if month in seen:
        return refuse("duplicate period")
    value = _parse_value(row.get("value"))
    if value is None:
        return refuse("missing value")
    if row.get("units") != "MBBL/D":
        return refuse(f"unexpected unit: {row.get('units')}")

    seen.add(month)
    record = {
        "record_id": f"ev_PET_{TRANSFERS_SERIES}_M_{first_day.strftime('%Y%m')}_first_release",
        "source": "EIA",
        "source_url": transfers_source_url(),
        "series_id": f"PET.{TRANSFERS_SERIES}.M",
        "observation_type": "flow",
        "value": value,
        "unit": "thousand b/d",
        "geography": "US",
        "observation_period": {"start": first_day.isoformat(), "end": last_day.isoformat()},
        "published_at": _iso_z(retrieved_at),
        "retrieved_at": _iso_z(retrieved_at),
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    _require_valid(record)
    return record, None


def _parse_month(raw: object) -> date | None:
    """The first day of a "YYYY-MM" month, or None."""
    if not isinstance(raw, str) or len(raw) != 7:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m").date()
    except ValueError:
        return None


def _transfers_url(api_key: str | None, length: int | None) -> str:
    pairs: list[tuple[str, str]] = [
        ("frequency", "monthly"),
        ("data[0]", "value"),
        ("facets[series][]", TRANSFERS_SERIES),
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
    return TRANSFERS_ENDPOINT + "?" + urlencode(pairs)


def _spot_url(api_key: str | None, length: int | None) -> str:
    pairs: list[tuple[str, str]] = [("frequency", "daily"), ("data[0]", "value")]
    pairs.extend(("facets[series][]", code) for code in SPOT_SERIES)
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
    return SPOT_ENDPOINT + "?" + urlencode(pairs)


def _spot_row_to_record(
    row: object, *, retrieved_at: datetime, seen: set[tuple[str, str]]
) -> tuple[dict | None, dict | None]:
    if not isinstance(row, dict):
        return None, {"period": None, "reason": "row is not an object"}

    period_raw = row.get("period")
    period = _parse_date(period_raw)
    code = row.get("series")
    if period is None:
        return None, {"period": period_raw, "reason": f"{code}: period is not a YYYY-MM-DD date"}
    period_key = period.isoformat()

    def refuse(reason: str) -> tuple[None, dict]:
        return None, {"period": period_key, "reason": f"{code}: {reason}"}

    if code not in SPOT_SERIES:
        return refuse("series is not WTI or Brent spot")
    if period.weekday() >= 5:
        return refuse("period is a weekend")
    if period > retrieved_at.astimezone(EASTERN).date():
        return refuse("period is after retrieved_at")
    if (code, period_key) in seen:
        return refuse("duplicate period")
    value = _parse_value(row.get("value"))
    if value is None:
        return refuse("missing value")
    if row.get("units") != _SPOT_UNITS:
        return refuse(f"unexpected unit: {row.get('units')}")

    seen.add((code, period_key))
    record = {
        "record_id": f"ev_PET_{code}_D_{period.strftime('%Y%m%d')}_first_release",
        "source": "EIA",
        "source_url": spot_source_url(),
        "series_id": f"PET.{code}.D",
        "observation_type": "price",
        "value": value,
        "unit": "USD/bbl",
        "currency": "USD",
        "geography": _SPOT_GEOGRAPHY[code],
        "observation_period": {"start": period_key, "end": period_key},
        "published_at": _iso_z(retrieved_at),
        "retrieved_at": _iso_z(retrieved_at),
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    _require_valid(record)
    return record, None
