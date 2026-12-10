"""NYMEX WTI crude (CL) daily settlement prices, per contract month, from Massive.

Massive (formerly Polygon) has a free "Futures Basic" plan for personal,
non-commercial use. Its daily session bars carry the exchange's official
settlement_price. Each run asks for four contracts: this calendar month's and
the next three (for example CLZ6, CLF7, CLG7, CLH7 in December 2026), looking
back ten days. That always covers the front two months, including just after
a contract expires, in 4 calls (the free plan allows 5 a minute).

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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from jsonschema import Draft202012Validator, FormatChecker

from steward.result import StewardResult

SOURCE_ID = "massive_futures"
BASE = "https://api.massive.com/futures/v1/aggs"
MONTH_CODES = "FGHJKMNQUVXZ"  # January .. December
LOOKBACK_DAYS = 10
CONTRACTS_PER_RUN = 4

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "evidence_record.schema.json").read_text()
)
_EVIDENCE = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())


def candidate_contracts(today: date) -> list[tuple[str, str]]:
    """(ticker, contract month) for this month and the next three, e.g. ("CLF7", "2027-01")."""
    out = []
    for step in range(CONTRACTS_PER_RUN):
        index = today.month - 1 + step
        year, month = today.year + index // 12, index % 12 + 1
        out.append((f"CL{MONTH_CODES[month - 1]}{year % 10}", f"{year:04d}-{month:02d}"))
    return out


def fetch_cl_settlements(
    *,
    api_key: str,
    retrieved_at: datetime,
    get_json: Callable[[str], object] | None = None,
) -> StewardResult:
    """Fetch the settled sessions of the candidate contracts. Problems never raise."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    read = get_json or _default_get_json
    today = retrieved_at.astimezone(timezone.utc).date()
    start = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    result = StewardResult()
    for ticker, month in candidate_contracts(today):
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
