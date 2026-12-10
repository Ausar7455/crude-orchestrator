"""NYMEX WTI crude (CL) daily settlement prices, per contract month, from Massive.

Massive (formerly Polygon) has a free "Futures Basic" plan for personal,
non-commercial use. Its daily session bars carry the exchange's official
settlement_price. Each run looks back ten days and asks for every contract
that may have been among the front six months on one of those days: 6 or 7
contracts, one call each (for example CLF7 to CLM7 on 10 December 2026). A CL
contract stops trading about three business days before the 25th of the month
before delivery: between the 18th and the 22nd once holidays are allowed for.
The free plan allows 5 calls a minute, so the calls are paced.

Which contract is "M1" is decided later, in core/calcs.py: an expired contract
has no more settlements, so M1 on a day is the earliest one that settled.

published_at is the time we first fetched a settlement: the only moment we
know it was available to us. The key is sent in the URL (Massive's apiKey
parameter); the gateway removes it from the audit log, and it is never stored
on a record. Only numbers, dates and the ticker are kept from a response.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from jsonschema import Draft202012Validator, FormatChecker

from steward.result import StewardResult

SOURCE_ID = "massive_futures"
BASE = "https://api.massive.com/futures/v1/aggs"
MONTH_CODES = "FGHJKMNQUVXZ"  # January .. December
LOOKBACK_DAYS = 10
CURVE_MONTHS = 6
EARLIEST_LAST_TRADING_DAY = 18  # day of the month before delivery
LATEST_LAST_TRADING_DAY = 22
CALLS_PER_MINUTE = 5

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json").read_text()
)
_EVIDENCE = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())


def candidate_contracts(today: date) -> list[tuple[str, str]]:
    """(ticker, contract month), e.g. ("CLF7", "2027-01"), for every contract that
    may have been among the front six months on a day of the lookback window.

    The first is the front month on the window's first day: next month's
    contract, or the one after if next month's may already have expired. The
    last is the sixth month after today's front, which moves one month on once
    next month's contract may have expired.
    """
    start = today - timedelta(days=LOOKBACK_DAYS)
    first = _month_index(start) + (1 if start.day <= LATEST_LAST_TRADING_DAY else 2)
    last = _month_index(today) + CURVE_MONTHS + (0 if today.day < EARLIEST_LAST_TRADING_DAY else 1)
    out = []
    for index in range(first, last + 1):
        year, month = index // 12, index % 12 + 1
        out.append((f"CL{MONTH_CODES[month - 1]}{year % 10}", f"{year:04d}-{month:02d}"))
    return out


def _month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


def fetch_cl_settlements(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], object] | None = None,
    pause: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> StewardResult:
    """Fetch the settled sessions of the candidate contracts. Problems never raise.

    Before a call that would be the sixth within a minute, it waits until the
    minute is over (a little over a minute when there are seven contracts).
    """
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    read = get_json or _default_get_json
    today = retrieved_at.astimezone(timezone.utc).date()
    start = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    result = StewardResult()
    sent: list[float] = []
    for ticker, month in candidate_contracts(today):
        if len(sent) >= CALLS_PER_MINUTE:
            wait = 61 - (clock() - sent[-CALLS_PER_MINUTE])  # one second spare
            if wait > 0:
                pause(wait)
        sent.append(clock())
        url = f"{BASE}/{ticker}?resolution=1session&window_start.gte={start}&limit=50&apiKey={api_key}"
        try:
            payload = read(url)
        except Exception as exc:  # the gateway redacts keys; strip it again to be sure
            result.open_issues.append(f"{ticker}: {str(exc).replace(api_key, 'REDACTED')}")
            continue
        rows = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            result.open_issues.append(f"{ticker}: the response has no results list")
            continue
        for row in rows:
            if not isinstance(row, dict) or "settlement_price" not in row:
                continue  # the session still trading has no settlement yet
            record, reason = _record(row, ticker, month, retrieved_at, today)
            if record is None:
                result.rejected.append({"period": f"{ticker} {row.get('session_end_date')}", "reason": reason})
            else:
                result.records.append(record)
    return result


def _record(row: dict, ticker: str, month: str, retrieved_at: datetime, today: date):
    if row.get("ticker") != ticker:
        return None, f"ticker {row.get('ticker')!r} is not the one asked for"
    price = row.get("settlement_price")
    if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price):
        return None, "settlement_price is not a number"
    raw_day = row.get("session_end_date")
    if not isinstance(raw_day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_day):
        return None, "session_end_date is not a date"
    try:
        day = date.fromisoformat(raw_day)
    except ValueError:
        return None, "session_end_date is not a date"
    if day > today:
        return None, "session_end_date is in the future"

    stamp = retrieved_at.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {
        "record_id": f"ev_NYMEX_CL_{month.replace('-', '_')}_{day.strftime('%Y%m%d')}",
        "source": "NYMEX",
        "source_url": f"{BASE}/{ticker}",
        "series_id": f"NYMEX.CL.{month}",
        "observation_type": "price",
        "value": price,
        "unit": "USD/bbl",
        "currency": "USD",
        "geography": "US",
        "observation_period": {"start": day.isoformat(), "end": day.isoformat()},
        "published_at": stamp,
        "retrieved_at": stamp,
        "vintage": "first_release",
        "contract": {"exchange": "NYMEX", "root": "CL", "contract_month": month,
                     "continuous": False, "roll_method": None},
        "transformations": ["settlement_price of the 1session bar from Massive"],
        "quality_flags": ["ok"],
    }
    errors = list(_EVIDENCE.iter_errors(record))
    if errors:
        return None, f"built record failed its schema: {errors[0].message}"
    return record, None


def _default_get_json(url: str) -> object:
    from core.gateway import default_gateway

    return default_gateway().fetch_json(SOURCE_ID, url)
