"""Tests for steward/futures.py: NYMEX WTI (CL) daily settlements from Massive. Written before the code.

The payload shape is copied from a live response on 2026-12-10 (CLF7, the
January 2027 contract). The session still trading has no settlement_price.
"""
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from steward.futures import candidate_contracts, fetch_cl_settlements

NOW = datetime(2026, 12, 10, 23, 0, tzinfo=timezone.utc)
KEY = "secret-key-123"


def bar(ticker, day, settle=None, **extra):
    row = {"ticker": ticker, "session_end_date": day, "open": 82.0, "close": 82.1, "volume": 1000}
    if settle is not None:
        row["settlement_price"] = settle
    row.update(extra)
    return row


PAYLOADS = {
    "CLF7": {"status": "OK", "results": [
        bar("CLF7", "2026-12-10"),
        bar("CLF7", "2026-12-09", 82.01),
        bar("CLF7", "2026-12-08", 82.29),
    ]},
    "CLG7": {"status": "OK", "results": [bar("CLG7", "2026-12-09", 81.18), bar("CLG7", "2026-12-08", 81.52)]},
    "CLH7": {"status": "OK", "results": [bar("CLH7", "2026-12-09", 80.55)]},
}


class Reader:
    def __init__(self, payloads=PAYLOADS):
        self.payloads = payloads
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        ticker = urlsplit(url).path.rsplit("/", 1)[-1]
        payload = self.payloads.get(ticker, {"status": "OK", "results": []})
        if isinstance(payload, Exception):
            raise payload
        return payload


class Clock:
    """A pretend clock: pausing moves it forward instead of waiting."""

    def __init__(self):
        self.now = 0.0
        self.pauses = []

    def __call__(self):
        return self.now

    def pause(self, seconds):
        self.pauses.append(seconds)
        self.now += seconds


def fetch(reader=None, retrieved_at=NOW, clock=None):
    clock = clock or Clock()
    return fetch_cl_settlements(api_key=KEY, retrieved_at=retrieved_at, get_json=reader or Reader(),
                                pause=clock.pause, clock=clock)


@pytest.mark.parametrize("today, tickers", [
    # Mid-month: January (CLF7) is the front until about the 20th, so M1-M6 is January to June.
    (date(2026, 12, 10), ["CLF7", "CLG7", "CLH7", "CLJ7", "CLK7", "CLM7"]),
    # From the 18th the front may roll, so July is added to keep six months after it.
    (date(2026, 12, 20), ["CLF7", "CLG7", "CLH7", "CLJ7", "CLK7", "CLM7", "CLN7"]),
    # Early in the month the ten-day window can still reach the old front's last days.
    (date(2027, 1, 1), ["CLF7", "CLG7", "CLH7", "CLJ7", "CLK7", "CLM7", "CLN7"]),
    (date(2027, 1, 5), ["CLG7", "CLH7", "CLJ7", "CLK7", "CLM7", "CLN7"]),
])
def test_candidates_cover_six_live_months_over_the_window(today, tickers):
    """CL stops trading about three business days before the 25th of the month before delivery."""
    assert [ticker for ticker, _ in candidate_contracts(today)] == tickers


def test_contract_months_are_named_in_full():
    assert candidate_contracts(date(2026, 12, 10))[0] == ("CLF7", "2027-01")


def test_settled_sessions_become_price_records():
    result = fetch()
    assert result.open_issues == [] and result.rejected == []
    ids = [r["record_id"] for r in result.records]
    assert ids == [
        "ev_NYMEX_CL_2027_01_20261209", "ev_NYMEX_CL_2027_01_20261208",
        "ev_NYMEX_CL_2027_02_20261209", "ev_NYMEX_CL_2027_02_20261208",
        "ev_NYMEX_CL_2027_03_20261209",
    ]
    first = result.records[0]
    assert first["value"] == 82.01
    assert first["unit"] == "USD/bbl"
    assert first["observation_type"] == "price"
    assert first["series_id"] == "NYMEX.CL.2027-01"
    assert first["observation_period"] == {"start": "2026-12-09", "end": "2026-12-09"}
    assert first["contract"] == {"exchange": "NYMEX", "root": "CL", "contract_month": "2027-01",
                                 "continuous": False, "roll_method": None}
    assert first["source_url"] == "https://api.massive.com/futures/v1/aggs/CLF7"


def test_the_first_fetch_is_the_publication_time():
    record = fetch().records[0]
    assert record["published_at"] == record["retrieved_at"] == "2026-12-10T23:00:00Z"


def test_a_session_without_a_settlement_is_skipped_quietly():
    assert "20261210" not in " ".join(r["record_id"] for r in fetch().records)


def test_requests_use_daily_sessions_and_the_key_never_reaches_a_record():
    reader = Reader()
    result = fetch(reader)
    query = parse_qs(urlsplit(reader.urls[1]).query)
    assert query["resolution"] == ["1session"]
    assert query["window_start.gte"] == ["2026-11-30"]
    assert query["apiKey"] == [KEY]
    assert len(reader.urls) == 6
    assert KEY not in str(result.records)


@pytest.mark.parametrize("row, reason", [
    (bar("CLG7", "2026-12-09", "81.18"), "settlement_price"),
    (bar("CLG7", "2026-12-09", True), "settlement_price"),
    (bar("CLG7", "2026-12-09", float("nan")), "settlement_price"),
    (bar("CLX6", "2026-12-09", 81.18), "ticker"),
    (bar("CLG7", "yesterday", 81.18), "session_end_date"),
    (bar("CLG7", "2026-12-11", 81.18), "future"),
])
def test_a_bad_row_is_rejected_with_a_reason(row, reason):
    payloads = dict(PAYLOADS, CLG7={"status": "OK", "results": [row]})
    result = fetch(Reader(payloads))
    [rejected] = result.rejected
    assert reason in rejected["reason"]
    assert all("2027_02" not in r["record_id"] for r in result.records)


def test_a_negative_settlement_is_kept():
    """WTI settled below zero in April 2020; that is a real price, not an error."""
    payloads = dict(PAYLOADS, CLG7={"status": "OK", "results": [bar("CLG7", "2026-12-09", -37.63)]})
    assert any(r["value"] == -37.63 for r in fetch(Reader(payloads)).records)


def test_a_failed_contract_is_an_issue_and_the_others_still_load():
    payloads = dict(PAYLOADS, CLH7=RuntimeError(f"HTTP Error 429 for apiKey={KEY}"))
    result = fetch(Reader(payloads))
    [issue] = result.open_issues
    assert "CLH7" in issue and KEY not in issue
    assert len(result.records) == 4


def test_a_payload_without_a_results_list_is_an_issue():
    payloads = dict(PAYLOADS, CLF7={"status": "ERROR", "error": "bad"})
    [issue] = fetch(Reader(payloads)).open_issues
    assert "CLF7" in issue


def test_calls_are_paced_to_five_a_minute():
    """Seven contracts: the sixth call waits until a minute has passed since the first."""
    clock = Clock()
    reader = Reader()
    fetch(reader, retrieved_at=datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc), clock=clock)
    assert len(reader.urls) == 7
    assert len(clock.pauses) == 1 and clock.pauses[0] >= 60


def test_six_calls_in_a_slow_minute_do_not_pause():
    clock = Clock()

    def slow(url):
        clock.now += 15  # each answer takes 15 seconds
        return Reader()(url)

    fetch(slow, clock=clock)
    assert clock.pauses == []


def test_retrieved_at_must_have_a_timezone():
    with pytest.raises(ValueError):
        fetch_cl_settlements(api_key=KEY, retrieved_at=datetime(2026, 12, 10), get_json=Reader())
