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


# --- Weekly crude balance: stocks plus the flows that move them -----------------

from steward.eia import BALANCE_SERIES, balance_source_url, fetch_weekly_crude_balance


def balance_rows(period="2026-11-27"):
    return [
        {"period": period, "series": "WCESTUS1", "value": "422194", "units": "MBBL"},
        {"period": period, "series": "WCRFPUS2", "value": "14088", "units": "MBBL/D"},
        {"period": period, "series": "WCRIMUS2", "value": "5704", "units": "MBBL/D"},
        {"period": period, "series": "WCREXUS2", "value": "3722", "units": "MBBL/D"},
        {"period": period, "series": "WCRRIUS2", "value": "17405", "units": "MBBL/D"},
        {"period": period, "series": "WCSSTUS1", "value": "270458", "units": "MBBL"},
        {"period": period, "series": "W_EPC0_SAX_YCUOK_MBBL", "value": "25023", "units": "MBBL"},
        {"period": period, "series": "WCESTP31", "value": "237861", "units": "MBBL"},
        {"period": period, "series": "WCEIMP32", "value": "737", "units": "MBBL/D"},
        {"period": period, "series": "WCRRIP32", "value": "9905", "units": "MBBL/D"},
    ]


def fetch_balance(rows, **kwargs):
    seen = []

    def get_json(url):
        seen.append(url)
        return payload(*rows)

    result = fetch_weekly_crude_balance(
        api_key="SECRETKEY123", retrieved_at=RETRIEVED_AT, get_json=get_json, **kwargs
    )
    return result, seen


def test_balance_covers_stocks_production_imports_exports_and_refinery_runs():
    assert BALANCE_SERIES[:6] == ("WCESTUS1", "WCRFPUS2", "WCRIMUS2", "WCREXUS2", "WCRRIUS2", "WCSSTUS1")


def test_balance_adds_cushing_and_gulf_coast_crude():
    # Ask Ray, 2026-12-10: Gulf Coast imports and runs show whether SPR sour
    # barrels replaced imports or fed refineries; Cushing stocks show whether
    # the effect reached the WTI delivery point. Same EIA route, same report.
    assert BALANCE_SERIES[6:] == ("W_EPC0_SAX_YCUOK_MBBL", "WCESTP31", "WCEIMP32", "WCRRIP32")
    result, _ = fetch_balance(balance_rows())
    by_series = {record["series_id"]: record for record in result.records}

    cushing = by_series["PET.W_EPC0_SAX_YCUOK_MBBL.W"]
    assert cushing["record_id"] == "ev_PET_W_EPC0_SAX_YCUOK_MBBL_W_20261127_first_release"
    assert (cushing["observation_type"], cushing["unit"], cushing["value"]) == ("stock", "thousand barrels", 25023)
    assert cushing["geography"] == "Cushing, OK"

    for code, kind, unit in (("WCESTP31", "stock", "thousand barrels"), ("WCEIMP32", "flow", "thousand b/d"),
                             ("WCRRIP32", "flow", "thousand b/d")):
        record = by_series[f"PET.{code}.W"]
        assert (record["observation_type"], record["unit"], record["geography"]) == (kind, unit, "PADD 3")
        assert record["published_at"] == "2026-12-02T15:30:00Z"
    # National series keep geography US.
    assert by_series["PET.WCESTUS1.W"]["geography"] == "US"


def test_spr_stocks_come_in_the_balance_as_a_stock_in_thousand_barrels():
    result, _ = fetch_balance(balance_rows())
    [spr] = [r for r in result.records if r["series_id"] == "PET.WCSSTUS1.W"]
    assert spr["record_id"] == "ev_PET_WCSSTUS1_W_20261127_first_release"
    assert spr["observation_type"] == "stock"
    assert spr["unit"] == "thousand barrels"
    assert spr["value"] == 270458


def test_one_week_of_the_balance_gives_one_valid_record_per_series():
    result, _ = fetch_balance(balance_rows())
    assert result.rejected == []
    assert result.open_issues == []
    by_series = {record["series_id"]: record for record in result.records}
    assert set(by_series) == {f"PET.{code}.W" for code in BALANCE_SERIES}
    assert all(VALIDATOR.is_valid(record) for record in result.records)

    stocks = by_series["PET.WCESTUS1.W"]
    assert stocks["record_id"] == "ev_PET_WCESTUS1_W_20261127_first_release"
    assert stocks["observation_type"] == "stock"
    assert stocks["unit"] == "thousand barrels"

    runs = by_series["PET.WCRRIUS2.W"]
    assert runs["record_id"] == "ev_PET_WCRRIUS2_W_20261127_first_release"
    assert runs["observation_type"] == "flow"
    assert runs["unit"] == "thousand b/d"
    assert runs["value"] == 17405
    # Flows come out in the same Wednesday 10:30 Eastern report as stocks.
    assert runs["published_at"] == "2026-12-02T15:30:00Z"
    assert runs["source_url"] == balance_source_url()


def test_balance_asks_for_every_series_and_enough_rows_for_the_weeks():
    _, seen = fetch_balance(balance_rows(), weeks=4)
    query = parse_qs(urlsplit(seen[0]).query)
    assert urlsplit(seen[0]).path == "/v2/petroleum/sum/sndw/data/"
    assert query["facets[series][]"] == list(BALANCE_SERIES)
    assert query["length"] == [str(4 * len(BALANCE_SERIES))]
    assert query["api_key"] == ["SECRETKEY123"]
    assert "api_key" not in balance_source_url()


def test_balance_defaults_to_eight_weeks_so_spr_releases_have_a_baseline_week():
    # Eight weeks reach back before a release whose window opened up to about
    # seven weeks ago, so core.calcs.spr_delivery_pace can measure the draw.
    _, seen = fetch_balance(balance_rows())
    assert parse_qs(urlsplit(seen[0]).query)["length"] == [str(8 * len(BALANCE_SERIES))]


def test_two_weeks_of_the_same_series_are_two_records():
    result, _ = fetch_balance(balance_rows("2026-11-27") + balance_rows("2026-11-20"))
    assert result.rejected == []
    assert len(result.records) == 2 * len(BALANCE_SERIES)
    ids = {record["record_id"] for record in result.records}
    assert "ev_PET_WCESTUS1_W_20261120_first_release" in ids


def test_a_flow_in_the_wrong_unit_is_rejected_and_names_its_series():
    rows = balance_rows()
    rows[2] = {**rows[2], "units": "MBBL"}  # imports reported as a level, not per day
    result, _ = fetch_balance(rows)
    assert len(result.records) == len(BALANCE_SERIES) - 1
    assert result.rejected == [{"period": "2026-11-27", "reason": "WCRIMUS2: unexpected unit: MBBL"}]


def test_a_series_outside_the_balance_is_rejected():
    rows = balance_rows() + [{"period": "2026-11-27", "series": "WCRNTUS2", "value": "1982", "units": "MBBL/D"}]
    result, _ = fetch_balance(rows)
    assert len(result.records) == len(BALANCE_SERIES)
    assert result.rejected == [{"period": "2026-11-27", "reason": "WCRNTUS2: series is not in the weekly balance"}]


def test_a_blank_flow_is_rejected_not_stored_as_zero():
    rows = balance_rows()
    rows[3] = {**rows[3], "value": ""}
    result, _ = fetch_balance(rows)
    assert all(record["series_id"] != "PET.WCREXUS2.W" for record in result.records)
    assert result.rejected == [{"period": "2026-11-27", "reason": "WCREXUS2: missing value"}]


def test_balance_weeks_must_be_at_least_one():
    with pytest.raises(EiaError):
        fetch_balance(balance_rows(), weeks=0)


# --- Daily spot prices: WTI Cushing and Brent -------------------------------------

from steward.eia import SPOT_SERIES, fetch_daily_spot_prices, fetch_eia_evidence, spot_source_url

SPOT_RETRIEVED = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)


def spot_rows(period="2026-12-01", wti="86.72", brent="98.28"):
    return [
        {"period": period, "series": "RWTC", "value": wti, "units": "$/BBL"},
        {"period": period, "series": "RBRTE", "value": brent, "units": "$/BBL"},
    ]


def fetch_spot(rows, **kwargs):
    seen = []

    def get_json(url):
        seen.append(url)
        return payload(*rows)

    result = fetch_daily_spot_prices(
        api_key="SECRETKEY123", retrieved_at=SPOT_RETRIEVED, get_json=get_json, **kwargs
    )
    return result, seen


def test_spot_covers_wti_and_brent():
    assert SPOT_SERIES == ("RWTC", "RBRTE")


def test_one_day_of_spot_gives_two_valid_price_records():
    result, _ = fetch_spot(spot_rows())
    assert result.rejected == []
    by_series = {record["series_id"]: record for record in result.records}
    assert set(by_series) == {"PET.RWTC.D", "PET.RBRTE.D"}
    assert all(VALIDATOR.is_valid(record) for record in result.records)

    wti = by_series["PET.RWTC.D"]
    assert wti["record_id"] == "ev_PET_RWTC_D_20261201_first_release"
    assert wti["observation_type"] == "price"
    assert wti["unit"] == "USD/bbl"
    assert wti["currency"] == "USD"
    assert wti["value"] == pytest.approx(86.72)
    assert wti["geography"] == "Cushing, OK"
    assert by_series["PET.RBRTE.D"]["geography"] == "Europe (Brent)"
    assert wti["source_url"] == spot_source_url()


def test_spot_published_at_is_when_we_first_saw_it():
    # EIA posts spot prices days late on a schedule we could not confirm.
    # The only time we know the price was public is when we fetched it.
    result, _ = fetch_spot(spot_rows())
    assert {record["published_at"] for record in result.records} == {"2026-12-06T08:00:00Z"}


def test_spot_asks_for_both_series_and_enough_rows_for_the_days():
    _, seen = fetch_spot(spot_rows(), days=10)
    query = parse_qs(urlsplit(seen[0]).query)
    assert urlsplit(seen[0]).path == "/v2/petroleum/pri/spt/data/"
    assert query["frequency"] == ["daily"]
    assert query["facets[series][]"] == list(SPOT_SERIES)
    assert query["length"] == ["20"]
    assert "api_key" not in spot_source_url()


def test_a_weekend_price_is_rejected():
    result, _ = fetch_spot(spot_rows(period="2026-11-29"))  # Sunday
    assert result.records == []
    assert result.rejected[0] == {"period": "2026-11-29", "reason": "RWTC: period is a weekend"}


def test_a_price_dated_after_the_fetch_is_rejected():
    result, _ = fetch_spot(spot_rows(period="2026-12-07"))
    assert result.records == []
    assert result.rejected[0]["reason"] == "RWTC: period is after retrieved_at"


def test_a_blank_price_is_rejected_not_stored_as_zero():
    result, _ = fetch_spot(spot_rows(wti=""))
    assert [record["series_id"] for record in result.records] == ["PET.RBRTE.D"]
    assert result.rejected == [{"period": "2026-12-01", "reason": "RWTC: missing value"}]


def test_a_spot_price_in_the_wrong_unit_is_rejected():
    rows = spot_rows()
    rows[1] = {**rows[1], "units": "$/GAL"}
    result, _ = fetch_spot(rows)
    assert result.rejected == [{"period": "2026-12-01", "reason": "RBRTE: unexpected unit: $/GAL"}]


def test_spot_days_must_be_at_least_one():
    with pytest.raises(EiaError):
        fetch_spot(spot_rows(), days=0)


def test_eia_evidence_joins_the_weekly_balance_and_spot_prices():
    def get_json(url):
        if "/pri/spt/" in url:
            return payload(*spot_rows())
        if "/sum/snd/" in url:
            return payload(transfer_row())
        return payload(*balance_rows())

    result = fetch_eia_evidence(api_key="SECRETKEY123", retrieved_at=SPOT_RETRIEVED, get_json=get_json)
    ids = {record["record_id"] for record in result.records}
    assert "ev_PET_WCESTUS1_W_20261127_first_release" in ids
    assert "ev_PET_RWTC_D_20261201_first_release" in ids
    assert "ev_PET_M_EPC0_TVP_NUS_MBBLD_M_202609_first_release" in ids
    assert len(result.records) == len(BALANCE_SERIES) + 3  # one week of the balance, two spot prices, one month
    assert result.rejected == []


# --- Monthly transfers to crude oil supply ----------------------------------------
#
# EIA's weekly balance closes with "transfers to crude oil supply" and an
# "adjustment"; the API carries neither weekly. The monthly transfers (crude
# side) come about two months late and give core/ a baseline for the first.

from steward.eia import TRANSFERS_SERIES, fetch_monthly_crude_transfers, transfers_source_url


def transfer_row(period="2026-09", value="846", **overrides):
    row = {"period": period, "series": TRANSFERS_SERIES, "value": value, "units": "MBBL/D"}
    row.update(overrides)
    return row


def fetch_transfers(*rows, **kwargs):
    seen = []

    def get_json(url):
        seen.append(url)
        return payload(*rows)

    result = fetch_monthly_crude_transfers(
        api_key="SECRETKEY123", retrieved_at=SPOT_RETRIEVED, get_json=get_json, **kwargs
    )
    return result, seen


def test_one_month_of_transfers_is_a_valid_flow_record():
    result, _ = fetch_transfers(transfer_row(), transfer_row(period="2026-08", value="747"))
    assert result.rejected == [] and result.open_issues == []
    first = result.records[0]
    assert VALIDATOR.is_valid(first)
    assert first["record_id"] == "ev_PET_M_EPC0_TVP_NUS_MBBLD_M_202609_first_release"
    assert first["series_id"] == "PET.M_EPC0_TVP_NUS_MBBLD.M"
    assert first["observation_type"] == "flow"
    assert first["unit"] == "thousand b/d"
    assert first["value"] == 846
    assert first["observation_period"] == {"start": "2026-09-01", "end": "2026-09-30"}
    assert first["source_url"] == transfers_source_url()
    assert result.records[1]["observation_period"]["end"] == "2026-08-31"


def test_transfers_published_at_is_when_we_first_saw_it():
    result, _ = fetch_transfers(transfer_row())
    assert result.records[0]["published_at"] == result.records[0]["retrieved_at"] == "2026-12-06T08:00:00Z"


def test_transfers_ask_for_the_monthly_series_newest_first():
    _, seen = fetch_transfers(transfer_row(), months=3)
    query = parse_qs(urlsplit(seen[0]).query)
    assert urlsplit(seen[0]).path == "/v2/petroleum/sum/snd/data/"
    assert query["frequency"] == ["monthly"]
    assert query["facets[series][]"] == [TRANSFERS_SERIES]
    assert query["length"] == ["3"]
    assert "api_key" not in transfers_source_url()


@pytest.mark.parametrize("row, reason", [
    (transfer_row(period="2026-09-30"), "period is not a YYYY-MM month"),
    (transfer_row(period="2026-13"), "period is not a YYYY-MM month"),
    (transfer_row(period="2026-12"), "month is not over at retrieved_at"),
    (transfer_row(value=""), "missing value"),
    (transfer_row(units="MBBL"), "unexpected unit: MBBL"),
    (transfer_row(series="M_EPL2_TVP_NUS_MBBLD"), "series is not"),
])
def test_a_bad_transfers_row_is_rejected(row, reason):
    result, _ = fetch_transfers(row)
    assert result.records == []
    assert reason in result.rejected[0]["reason"]


def test_a_duplicate_month_is_rejected():
    result, _ = fetch_transfers(transfer_row(), transfer_row(value="900"))
    assert [r["value"] for r in result.records] == [846]
    assert result.rejected[0]["reason"].endswith("duplicate period")


def test_no_transfers_rows_is_an_issue():
    result, _ = fetch_transfers()
    assert result.open_issues == ["EIA transfers returned no rows"]
