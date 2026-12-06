"""Tests for the CFTC data steward. Written before the fetcher."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from core.calcs import point_in_time
from steward.cftc import (
    CftcError,
    fetch_crude_oil_cot,
    records_from_payload,
    request_url,
    source_url,
)

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "contracts" / "evidence_record.schema.json").read_text()
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())

RETRIEVED_AT = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)
EASTERN = ZoneInfo("America/New_York")

# One disaggregated futures-only row for NYMEX WTI (CFTC code 067651).
# The names with a doubled underscore are CFTC's own field names.
POSITIONS = {
    "open_interest_all": 1000,
    "prod_merc_positions_long": 100,
    "prod_merc_positions_short": 200,
    "swap_positions_long_all": 10,
    "swap__positions_short_all": 20,
    "swap__positions_spread_all": 30,
    "m_money_positions_long_all": 40,
    "m_money_positions_short_all": 50,
    "m_money_positions_spread": 60,
    "other_rept_positions_long": 70,
    "other_rept_positions_short": 80,
    "other_rept_positions_spread": 90,
    "nonrept_positions_long_all": 15,
    "nonrept_positions_short_all": 25,
}

SERIES_VALUES = {
    "CFTC.DISAGG.FUT.067651.OI": 1000,
    "CFTC.DISAGG.FUT.067651.PM_LONG": 100,
    "CFTC.DISAGG.FUT.067651.PM_SHORT": 200,
    "CFTC.DISAGG.FUT.067651.SWAP_LONG": 10,
    "CFTC.DISAGG.FUT.067651.SWAP_SHORT": 20,
    "CFTC.DISAGG.FUT.067651.SWAP_SPREAD": 30,
    "CFTC.DISAGG.FUT.067651.MM_LONG": 40,
    "CFTC.DISAGG.FUT.067651.MM_SHORT": 50,
    "CFTC.DISAGG.FUT.067651.MM_SPREAD": 60,
    "CFTC.DISAGG.FUT.067651.OTHER_LONG": 70,
    "CFTC.DISAGG.FUT.067651.OTHER_SHORT": 80,
    "CFTC.DISAGG.FUT.067651.OTHER_SPREAD": 90,
    "CFTC.DISAGG.FUT.067651.NONREP_LONG": 15,
    "CFTC.DISAGG.FUT.067651.NONREP_SHORT": 25,
}


def cot_row(**overrides):
    row = {
        "report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000",  # Tuesday
        "cftc_contract_market_code": "067651",
        "futonly_or_combined": "FutOnly",
        "market_and_exchange_names": "WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE",
    }
    row.update({key: str(value) for key, value in POSITIONS.items()})
    row.update(overrides)
    return row


def one_week(**overrides):
    return records_from_payload(
        [cot_row(**overrides)],
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )


def test_one_week_becomes_one_schema_valid_record_per_position():
    result = one_week()
    assert result.rejected == []
    assert result.open_issues == []
    assert len(result.records) == len(SERIES_VALUES)
    assert all(VALIDATOR.is_valid(record) for record in result.records)
    assert {record["series_id"]: record["value"] for record in result.records} == SERIES_VALUES

    managed_money_long = next(
        record for record in result.records if record["series_id"].endswith("MM_LONG")
    )
    assert managed_money_long == {
        "record_id": "ev_CFTC_067651_MM_LONG_20261201_first_release",
        "source": "CFTC",
        "source_url": source_url(),
        "series_id": "CFTC.DISAGG.FUT.067651.MM_LONG",
        "observation_type": "position",
        "value": 40,
        "unit": "contracts",
        "geography": "US",
        "observation_period": {"start": "2026-12-01", "end": "2026-12-01"},
        "published_at": "2026-12-04T20:30:00Z",  # Friday 15:30 Eastern Standard Time
        "retrieved_at": "2026-12-05T16:00:00Z",
        "vintage": "first_release",
        "quality_flags": ["ok"],
        "contract": {"exchange": "NYMEX", "root": "CL"},
    }


def test_summer_release_is_1530_eastern_daylight_time():
    # Tuesday 2026-07-07 is published Friday 2026-07-10 at 15:30 EDT (19:30 UTC).
    result = records_from_payload(
        [cot_row(report_date_as_yyyy_mm_dd="2026-07-07T00:00:00.000")],
        retrieved_at=datetime(2026, 7, 11, 12, 0, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert {record["published_at"] for record in result.records} == {"2026-07-10T19:30:00Z"}


def test_point_in_time_uses_the_friday_release_not_the_tuesday():
    record = next(record for record in one_week().records if record["series_id"].endswith("OI"))
    tuesday_night = datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc)
    release = datetime(2026, 12, 4, 20, 30, tzinfo=timezone.utc)
    assert point_in_time([record], tuesday_night) == []
    assert point_in_time([record], release) == [record]


def test_holiday_override_replaces_the_default_friday():
    shifted = datetime(2026, 12, 3, 16, 0, tzinfo=EASTERN)  # Thursday 16:00 EST
    result = records_from_payload(
        [cot_row()],
        retrieved_at=datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc),
        source_url=source_url(),
        published_at_overrides={"2026-12-01": shifted},
    )
    assert {record["published_at"] for record in result.records} == {"2026-12-03T21:00:00Z"}


def test_override_on_or_before_the_tuesday_is_rejected():
    too_early = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)
    result = records_from_payload(
        [cot_row()],
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
        published_at_overrides={"2026-12-01": too_early},
    )
    assert result.records == []
    assert result.rejected == [
        {"period": "2026-12-01", "reason": "published_at is not after the observation period"}
    ]


def test_override_must_be_timezone_aware():
    with pytest.raises(ValueError):
        records_from_payload(
            [cot_row()],
            retrieved_at=RETRIEVED_AT,
            source_url=source_url(),
            published_at_overrides={"2026-12-01": datetime(2026, 12, 4, 20, 30)},
        )


def test_missing_position_is_rejected_and_not_stored_as_zero():
    result = one_week(m_money_positions_long_all=None)
    assert all(record["series_id"] != "CFTC.DISAGG.FUT.067651.MM_LONG" for record in result.records)
    assert all(record["value"] != 0 for record in result.records)
    assert result.rejected == [
        {"period": "2026-12-01", "reason": "missing value: m_money_positions_long_all"}
    ]
    assert len(result.records) == len(SERIES_VALUES) - 1


def test_blank_position_is_rejected():
    for bad in ("", "NA", False):
        result = one_week(m_money_positions_short_all=bad)
        assert result.rejected == [
            {"period": "2026-12-01", "reason": "missing value: m_money_positions_short_all"}
        ]


def test_report_date_that_is_not_a_tuesday_is_rejected():
    result = one_week(report_date_as_yyyy_mm_dd="2026-12-02T00:00:00.000")
    assert result.records == []
    assert result.rejected == [{"period": "2026-12-02", "reason": "report date is not a Tuesday"}]


def test_unreadable_report_date_is_rejected():
    result = one_week(report_date_as_yyyy_mm_dd="12/01/2026")
    assert result.records == []
    assert result.rejected == [
        {"period": "12/01/2026", "reason": "report date is not a YYYY-MM-DD date"}
    ]


def test_other_markets_are_rejected():
    result = one_week(cftc_contract_market_code="067411")
    assert result.records == []
    assert result.rejected == [{"period": "2026-12-01", "reason": "market is not 067651"}]


def test_combined_report_is_rejected():
    result = one_week(futonly_or_combined="Combined")
    assert result.records == []
    assert result.rejected == [{"period": "2026-12-01", "reason": "report is not futures-only"}]


def test_row_not_yet_public_is_rejected():
    # Thursday, before the Friday 15:30 release.
    result = records_from_payload(
        [cot_row()],
        retrieved_at=datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert result.records == []
    assert result.rejected == [
        {"period": "2026-12-01", "reason": "value is not yet public at retrieved_at"}
    ]


def test_row_retrieved_at_the_release_instant_is_kept():
    result = records_from_payload(
        [cot_row()],
        retrieved_at=datetime(2026, 12, 4, 20, 30, tzinfo=timezone.utc),
        source_url=source_url(),
    )
    assert result.rejected == []
    assert len(result.records) == len(SERIES_VALUES)


def test_retrieved_at_must_be_timezone_aware():
    with pytest.raises(ValueError):
        records_from_payload(
            [cot_row()],
            retrieved_at=datetime(2026, 12, 5, 16, 0),
            source_url=source_url(),
        )


def test_duplicate_report_date_keeps_the_first_row():
    first = cot_row()
    second = cot_row(m_money_positions_long_all="999")
    result = records_from_payload(
        [first, second],
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert len(result.records) == len(SERIES_VALUES)
    assert result.rejected == [{"period": "2026-12-01", "reason": "duplicate report date"}]
    managed_money_long = next(
        record for record in result.records if record["series_id"].endswith("MM_LONG")
    )
    assert managed_money_long["value"] == 40


def test_empty_response_is_an_open_issue():
    result = records_from_payload([], retrieved_at=RETRIEVED_AT, source_url=source_url())
    assert result.records == []
    assert result.rejected == []
    assert result.open_issues == ["CFTC returned no rows"]


def test_response_that_is_not_a_list_is_an_open_issue():
    result = records_from_payload(
        {"message": "nope"},
        retrieved_at=RETRIEVED_AT,
        source_url=source_url(),
    )
    assert result.open_issues == ["CFTC response was not a list of rows"]


def test_source_url_must_not_carry_an_app_token():
    with pytest.raises(ValueError):
        records_from_payload(
            [cot_row()],
            retrieved_at=RETRIEVED_AT,
            source_url="https://publicreporting.cftc.gov/resource/72hh-3qpy.json?$$app_token=SECRET",
        )


def test_request_url_filters_wti_and_hides_the_token_on_the_public_url():
    url = request_url(length=4, app_token="SECRETTOKEN")
    query = parse_qs(urlsplit(url).query)
    assert urlsplit(url).netloc == "publicreporting.cftc.gov"
    assert urlsplit(url).path == "/resource/72hh-3qpy.json"
    assert query["$where"] == ["cftc_contract_market_code='067651'"]
    assert query["$order"] == ["report_date_as_yyyy_mm_dd DESC"]
    assert query["$limit"] == ["4"]
    assert query["$$app_token"] == ["SECRETTOKEN"]

    public = parse_qs(urlsplit(source_url()).query)
    assert public["$where"] == ["cftc_contract_market_code='067651'"]
    assert "$$app_token" not in public
    assert "$limit" not in public
    assert "SECRETTOKEN" not in source_url()


def test_fetch_works_without_a_token_and_hides_a_token_on_failure():
    seen = []

    def get_json(url):
        seen.append(url)
        return [cot_row()]

    result = fetch_crude_oil_cot(retrieved_at=RETRIEVED_AT, get_json=get_json, length=1)
    assert "app_token" not in seen[0]
    assert len(result.records) == len(SERIES_VALUES)
    assert all(VALIDATOR.is_valid(record) for record in result.records)

    def explode(url):
        raise RuntimeError(f"boom {url}")

    with pytest.raises(CftcError) as exc:
        fetch_crude_oil_cot(
            retrieved_at=RETRIEVED_AT,
            get_json=explode,
            app_token="SECRETTOKEN",
        )
    assert "SECRETTOKEN" not in str(exc.value)


def test_api_error_object_is_an_exception():
    def get_json(url):
        return {"error": True, "message": "bad token SECRETTOKEN"}

    with pytest.raises(CftcError) as exc:
        fetch_crude_oil_cot(
            retrieved_at=RETRIEVED_AT,
            get_json=get_json,
            app_token="SECRETTOKEN",
        )
    assert "SECRETTOKEN" not in str(exc.value)
    assert "bad token" in str(exc.value)


def test_length_must_be_at_least_one():
    with pytest.raises(CftcError):
        fetch_crude_oil_cot(
            retrieved_at=RETRIEVED_AT,
            length=0,
            get_json=lambda url: [],
        )


def test_default_reader_hides_the_token_when_the_connection_fails(monkeypatch, tmp_path):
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
    with pytest.raises(CftcError) as exc:
        fetch_crude_oil_cot(retrieved_at=RETRIEVED_AT, app_token="SECRETTOKEN")
    assert "SECRETTOKEN" not in str(exc.value)
