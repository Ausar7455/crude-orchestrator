"""Tests for the EIA data steward. Written before the fetcher."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from core.calcs import point_in_time
from steward.eia import (
    EiaError,
    fetch_weekly_crude_stocks,
    records_from_payload,
    request_url,
    source_url,
)

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "contracts" / "evidence_record.schema.json").read_text()
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())

RETRIEVED_AT = datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc)
EASTERN = ZoneInfo("America/New_York")


def payload(*rows):
    return {"response": {"data": list(rows)}}


def stock_row(**overrides):
    row = {
        "period": "2026-11-27",  # Friday
        "series": "WCESTUS1",
        "value": "419800",
        "units": "MBBL",
    }
    row.update(overrides)
    return row


def one_week(**overrides):
    return records_from_payload(
        payload(stock_row(**overrides)),
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )


def test_one_week_matches_the_evidence_schema():
    result = one_week()
    assert result.rejected == []
    assert result.open_issues == []
    record = result.records[0]
    assert VALIDATOR.is_valid(record)
    assert record == {
        "record_id": "ev_PET_WCESTUS1_W_20261127_first_release",
        "source": "EIA",
        "source_url": source_url(),
        "series_id": "PET.WCESTUS1.W",
        "observation_type": "stock",
        "value": 419800,
        "unit": "thousand barrels",
        "geography": "US",
        "observation_period": {"start": "2026-11-27", "end": "2026-11-27"},
        "published_at": "2026-12-02T15:30:00Z",  # Wednesday 10:30 Eastern Standard Time
        "retrieved_at": "2026-12-03T16:00:00Z",
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }


def test_summer_release_is_1030_eastern_daylight_time():
    # Friday 2026-07-10 is published Wednesday 2026-07-15 at 10:30 EDT (14:30 UTC).
    result = records_from_payload(
        payload(stock_row(period="2026-07-10", value="410000")),
        retrieved_at=datetime(2026, 7, 16, 12, 0, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert result.records[0]["published_at"] == "2026-07-15T14:30:00Z"
    assert VALIDATOR.is_valid(result.records[0])


def test_point_in_time_uses_the_wednesday_release_not_the_friday():
    record = one_week().records[0]
    friday_night = datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc)
    release = datetime(2026, 12, 2, 15, 30, tzinfo=timezone.utc)
    assert point_in_time([record], friday_night) == []
    assert point_in_time([record], release) == [record]


def test_holiday_override_replaces_the_default_wednesday():
    shifted = datetime(2026, 12, 3, 11, 0, tzinfo=EASTERN)  # Thursday 11:00 EST
    result = records_from_payload(
        payload(stock_row()),
        retrieved_at=datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc),
        source_url=source_url(),
        published_at_overrides={"2026-11-27": shifted},
    )
    assert result.records[0]["published_at"] == "2026-12-03T16:00:00Z"


def test_override_on_or_before_the_friday_is_rejected():
    too_early = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)
    result = records_from_payload(
        payload(stock_row()),
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
        published_at_overrides={"2026-11-27": too_early},
    )
    assert result.records == []
    assert result.rejected == [
        {"period": "2026-11-27", "reason": "published_at is not after the observation period"}
    ]


def test_row_retrieved_at_the_release_instant_is_kept():
    result = records_from_payload(
        payload(stock_row()),
        retrieved_at=datetime(2026, 12, 2, 15, 30, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert result.rejected == []
    assert len(result.records) == 1


def test_override_must_be_timezone_aware():
    with pytest.raises(ValueError):
        records_from_payload(
            payload(stock_row()),
            retrieved_at=RETRIEVED_AT,
            source_url=source_url(),
            published_at_overrides={"2026-11-27": datetime(2026, 12, 3, 15, 30)},
        )


def test_missing_values_are_rejected_and_not_stored_as_zero():
    for bad in (None, "", "NA", "nope", False):
        result = one_week(value=bad)
        assert result.records == []
        assert result.rejected == [{"period": "2026-11-27", "reason": "missing value"}]


def test_fractional_stock_stays_fractional():
    result = one_week(value="419800.5")
    assert result.records[0]["value"] == pytest.approx(419800.5)


def test_unknown_unit_is_rejected():
    result = one_week(units="BBL")
    assert result.records == []
    assert result.rejected == [{"period": "2026-11-27", "reason": "unexpected unit: BBL"}]


def test_period_that_is_not_a_friday_is_rejected():
    result = one_week(period="2026-11-26")
    assert result.records == []
    assert result.rejected == [{"period": "2026-11-26", "reason": "period is not a Friday"}]


def test_unreadable_period_is_rejected():
    result = one_week(period="11/27/2026")
    assert result.records == []
    assert result.rejected == [
        {"period": "11/27/2026", "reason": "period is not a YYYY-MM-DD date"}
    ]


def test_wrong_series_is_rejected():
    result = one_week(series="WCRSTUS1")
    assert result.records == []
    assert result.rejected == [{"period": "2026-11-27", "reason": "series is not WCESTUS1"}]


def test_row_not_yet_public_is_rejected():
    # Tuesday, before the Wednesday 10:30 release.
    result = records_from_payload(
        payload(stock_row()),
        retrieved_at=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert result.records == []
    assert result.rejected == [
        {"period": "2026-11-27", "reason": "value is not yet public at retrieved_at"}
    ]


def test_retrieved_at_must_be_timezone_aware():
    with pytest.raises(ValueError):
        records_from_payload(
            payload(stock_row()),
            retrieved_at=datetime(2026, 12, 3, 16, 0),
            source_url=source_url(),
        )


def test_duplicate_period_keeps_the_first_row():
    result = records_from_payload(
        payload(stock_row(value="1"), stock_row(value="2")),
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert [r["value"] for r in result.records] == [1]
    assert result.rejected == [{"period": "2026-11-27", "reason": "duplicate period"}]


def test_non_object_row_is_rejected():
    result = records_from_payload(
        payload("nope"),
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert result.records == []
    assert result.rejected == [{"period": None, "reason": "row is not an object"}]


def test_empty_response_is_an_open_issue():
    result = records_from_payload(
        {"response": {"data": []}},
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert result.records == []
    assert result.rejected == []
    assert result.open_issues == ["EIA returned no rows"]


def test_response_that_is_not_a_list_is_an_open_issue():
    result = records_from_payload(
        {"response": {}},
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert result.records == []
    assert result.open_issues == ["EIA response was not a list of rows"]


def test_source_url_must_not_carry_the_api_key():
    with pytest.raises(ValueError):
        records_from_payload(
            payload(stock_row()),
            retrieved_at=RETRIEVED_AT,
            source_url="https://api.eia.gov/v2/petroleum/stoc/wstk/data/?api_key=SECRETKEY123",
        )


def test_request_url_has_the_key_and_the_public_url_does_not():
    url = request_url(api_key="SECRETKEY123", length=4)
    query = parse_qs(urlsplit(url).query)
    assert urlsplit(url).netloc == "api.eia.gov"
    assert urlsplit(url).path == "/v2/petroleum/stoc/wstk/data/"
    assert query["frequency"] == ["weekly"]
    assert query["facets[series][]"] == ["WCESTUS1"]
    assert query["length"] == ["4"]
    assert query["sort[0][column]"] == ["period"]
    assert query["sort[0][direction]"] == ["desc"]
    assert query["api_key"] == ["SECRETKEY123"]

    public = parse_qs(urlsplit(source_url()).query)
    assert "api_key" not in public
    assert "SECRETKEY123" not in source_url()
    assert public["facets[series][]"] == ["WCESTUS1"]


def test_fetch_uses_the_injected_reader_and_hides_the_key_on_failure():
    seen = []

    def get_json(url):
        seen.append(url)
        return payload(stock_row())

    result = fetch_weekly_crude_stocks(
        api_key="SECRETKEY123",
        retrieved_at=RETRIEVED_AT,
        get_json=get_json,
        length=1,
    )
    assert parse_qs(urlsplit(seen[0]).query)["api_key"] == ["SECRETKEY123"]
    assert "SECRETKEY123" not in result.records[0]["source_url"]
    assert VALIDATOR.is_valid(result.records[0])

    def explode(url):
        raise RuntimeError(f"boom {url}")

    with pytest.raises(EiaError) as exc:
        fetch_weekly_crude_stocks(
            api_key="SECRETKEY123",
            retrieved_at=RETRIEVED_AT,
            get_json=explode,
        )
    assert "SECRETKEY123" not in str(exc.value)


def test_length_must_be_at_least_one():
    with pytest.raises(EiaError):
        fetch_weekly_crude_stocks(
            api_key="SECRETKEY123",
            retrieved_at=RETRIEVED_AT,
            length=0,
            get_json=lambda url: {},
        )


def test_fetch_refuses_a_blank_key_without_calling_the_reader():
    def get_json(url):
        raise AssertionError("should not be called")

    with pytest.raises(EiaError):
        fetch_weekly_crude_stocks(
            api_key="  ",
            retrieved_at=RETRIEVED_AT,
            get_json=get_json,
        )


def test_api_error_object_hides_the_key():
    def get_json(url):
        return {"error": "invalid api_key: SECRETKEY123"}

    with pytest.raises(EiaError) as exc:
        fetch_weekly_crude_stocks(
            api_key="SECRETKEY123",
            retrieved_at=RETRIEVED_AT,
            get_json=get_json,
        )
    assert "SECRETKEY123" not in str(exc.value)
    assert "invalid api_key" in str(exc.value)


def test_default_reader_hides_the_key_when_the_connection_fails(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    def explode(req, timeout=30):
        raise urllib.error.URLError(req.full_url)

    import core.gateway

    class Opener:
        def open(self, url, timeout=30):
            return explode(urllib.request.Request(url), timeout)

    monkeypatch.setattr(core.gateway, "_OPENER", Opener())
    monkeypatch.setattr(core.gateway, "ROOT", tmp_path)
    with pytest.raises(EiaError) as exc:
        fetch_weekly_crude_stocks(api_key="SECRETKEY123", retrieved_at=RETRIEVED_AT)
    assert "SECRETKEY123" not in str(exc.value)
