"""Tests for the GDELT news-volume steward. Written before the fetcher."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from core.gateway import GatewayBlocked
from steward.gdelt import (
    TERMS,
    GdeltError,
    fetch_news_volume,
    records_from_payload,
    request_url,
)

SCHEMA = json.loads((Path(__file__).parents[1] / "contracts" / "evidence_record.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
RETRIEVED_AT = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)


def timeline(*points):
    return {"timeline": [{"series": "Volume Intensity",
                          "data": [{"date": d, "value": v} for d, v in points]}]}


def test_terms_are_a_short_crude_list():
    assert set(TERMS) == {"red_sea_shipping", "houthi", "strait_of_hormuz", "opec_cut", "refinery_outage"}


def test_request_url_asks_for_daily_volume_on_the_official_api():
    url = request_url('"Strait of Hormuz"', end=RETRIEVED_AT, days=14)
    parts = urlsplit(url)
    q = parse_qs(parts.query)
    assert parts.scheme == "https" and parts.hostname == "api.gdeltproject.org"
    assert parts.path == "/api/v2/doc/doc"
    assert q["mode"] == ["timelinevol"] and q["format"] == ["json"]
    assert q["query"] == ['"Strait of Hormuz"']
    assert q["enddatetime"] == ["20261206000000"]   # last full UTC day ends at midnight
    assert q["startdatetime"] == ["20261122000000"]  # 14 days: daily resolution


def test_records_are_valid_daily_points_for_completed_days_only():
    p = timeline(("20261204T000000Z", 0.0123), ("20261205T000000Z", 0.02), ("20261206T000000Z", 0.5))
    result = records_from_payload(p, term_id="houthi", query="Houthi", retrieved_at=RETRIEVED_AT)
    assert [r["observation_period"]["start"] for r in result.records] == ["2026-12-04", "2026-12-05"]
    rec = result.records[0]
    assert not list(VALIDATOR.iter_errors(rec))
    assert rec["record_id"] == "ev_gdelt_houthi_20261204"
    assert rec["source"] == "GDELT" and rec["series_id"] == "GDELT.DOC.TIMELINEVOL.houthi"
    assert rec["observation_type"] == "estimate" and rec["value"] == 0.0123
    assert rec["unit"] == "percent of monitored news articles"
    assert rec["published_at"] == "2026-12-05T01:00:00Z"  # day end + 1 hour
    assert "query=Houthi" in rec["transformations"]


def test_missing_or_bad_shape_is_an_open_issue_not_a_crash():
    assert records_from_payload({}, term_id="houthi", query="Houthi", retrieved_at=RETRIEVED_AT).open_issues
    bad = timeline(("not-a-date", 1), ("20261204T000000Z", "x"))
    r = records_from_payload(bad, term_id="houthi", query="Houthi", retrieved_at=RETRIEVED_AT)
    assert not r.records and len(r.rejected) == 2


def test_fetch_is_slow_and_sequential():
    calls, sleeps = [], []
    def get_json(url):
        calls.append(url)
        return timeline(("20261205T000000Z", 0.1))
    result = fetch_news_volume(retrieved_at=RETRIEVED_AT, get_json=get_json, sleep=sleeps.append)
    assert len(calls) == len(TERMS) and len(result.records) == len(TERMS)
    assert len(sleeps) == len(TERMS) - 1 and min(sleeps) >= 6


def test_rate_limit_backs_off_then_reports_an_issue():
    sleeps = []
    def get_json(url):
        raise GatewayBlocked("gdelt_doc: HTTPError: HTTP Error 429: Too Many Requests")
    result = fetch_news_volume(retrieved_at=RETRIEVED_AT, get_json=get_json, sleep=sleeps.append,
                               terms={"houthi": "Houthi"}, max_retries=3)
    assert sleeps == [15, 30, 60]
    assert result.open_issues and "429" in result.open_issues[0]


def test_a_plain_text_error_page_is_an_issue():
    def get_json(url):
        raise ValueError("Expecting value: line 1 column 1")
    result = fetch_news_volume(retrieved_at=RETRIEVED_AT, get_json=get_json, sleep=lambda s: None,
                               terms={"houthi": "Houthi"})
    assert result.open_issues and not result.records


def test_requires_timezone_aware_time():
    with pytest.raises(GdeltError):
        fetch_news_volume(retrieved_at=datetime(2026, 12, 6), get_json=lambda u: {}, sleep=lambda s: None)


def test_yesterday_is_withheld_until_its_publication_time():
    early = datetime(2026, 12, 6, 0, 30, tzinfo=timezone.utc)
    p = timeline(("20261204T000000Z", 0.1), ("20261205T000000Z", 0.2))
    days = [r["observation_period"]["start"] for r in
            records_from_payload(p, term_id="houthi", query="Houthi", retrieved_at=early).records]
    assert days == ["2026-12-04"]  # Dec 5 becomes public at 01:00 UTC on Dec 6


def test_windows_too_short_for_daily_steps_are_refused():
    with pytest.raises(GdeltError):
        request_url("Houthi", end=RETRIEVED_AT, days=7)


def test_sub_daily_points_are_rejected_not_merged():
    p = timeline(("20261204T000000Z", 0.1), ("20261204T001500Z", 0.2), ("20261204T010000Z", 0.3))
    r = records_from_payload(p, term_id="houthi", query="Houthi", retrieved_at=RETRIEVED_AT)
    assert [x["value"] for x in r.records] == [0.1]
    assert len(r.rejected) == 2
