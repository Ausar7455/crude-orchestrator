"""Tests for core.calcs.weekly_crude_balance. Written before the code.

The numbers are the EIA weekly first releases for 2026-11-27 and 2026-12-04.
"""
import pytest

from core.calcs import weekly_crude_balance

SERIES = {
    "stocks": ("PET.WCESTUS1.W", "WCESTUS1", "thousand barrels"),
    "production": ("PET.WCRFPUS2.W", "WCRFPUS2", "thousand b/d"),
    "imports": ("PET.WCRIMUS2.W", "WCRIMUS2", "thousand b/d"),
    "exports": ("PET.WCREXUS2.W", "WCREXUS2", "thousand b/d"),
    "refinery_inputs": ("PET.WCRRIUS2.W", "WCRRIUS2", "thousand b/d"),
    "spr_stocks": ("PET.WCSSTUS1.W", "WCSSTUS1", "thousand barrels"),
}


def rec(kind, week, value, published_at=None, vintage="first_release"):
    series_id, short, unit = SERIES[kind]
    return {
        "record_id": f"ev_PET_{short}_W_{week.replace('-', '')}_{vintage}",
        "source": "EIA",
        "series_id": series_id,
        "value": value,
        "unit": unit,
        "observation_period": {"start": week, "end": week},
        "published_at": published_at or f"{week}T15:30:00Z",
        "vintage": vintage,
    }


def two_weeks():
    return [
        rec("stocks", "2026-11-27", 422194),
        rec("stocks", "2026-12-04", 424555),
        rec("production", "2026-12-04", 14215),
        rec("imports", "2026-12-04", 6444),
        rec("exports", "2026-12-04", 3538),
        rec("refinery_inputs", "2026-12-04", 17442),
    ]


def test_one_week_of_flows_and_two_weeks_of_stocks():
    [week] = weekly_crude_balance(two_weeks())
    assert week["week_ending"] == "2026-12-04"
    # 14215 + 6444 - 3538 - 17442
    assert week["flow_balance_kbd"] == -321
    # seven days of that flow
    assert week["implied_stock_change_kbbl"] == -2247
    # 424555 - 422194
    assert week["reported_stock_change_kbbl"] == 2361
    # what the five series do not explain (EIA's adjustment, mostly)
    assert week["unexplained_kbbl"] == 4608
    assert sorted(week["records"]) == sorted(r["record_id"] for r in two_weeks())


def test_a_week_without_the_prior_weeks_stocks_is_skipped():
    records = [r for r in two_weeks() if r["observation_period"]["end"] != "2026-11-27"]
    assert weekly_crude_balance(records) == []


def test_a_week_missing_one_flow_is_skipped():
    records = [r for r in two_weeks() if r["series_id"] != "PET.WCREXUS2.W"]
    assert weekly_crude_balance(records) == []


def test_other_series_are_ignored():
    other = dict(rec("stocks", "2026-12-04", 1), series_id="PET.RWTC.D", unit="USD/bbl")
    assert len(weekly_crude_balance(two_weeks() + [other])) == 1


def test_the_latest_published_value_wins():
    revised = rec("imports", "2026-12-04", 6544, published_at="2026-12-16T15:30:00Z", vintage="revised")
    [week] = weekly_crude_balance(two_weeks() + [revised])
    assert week["flow_balance_kbd"] == -221
    assert revised["record_id"] in week["records"]
    assert "ev_PET_WCRIMUS2_W_20261204_first_release" not in week["records"]


def test_weeks_come_out_oldest_first():
    records = two_weeks() + [
        rec("stocks", "2026-11-20", 418906),
        rec("production", "2026-11-27", 14088),
        rec("imports", "2026-11-27", 5704),
        rec("exports", "2026-11-27", 3722),
        rec("refinery_inputs", "2026-11-27", 17405),
    ]
    weeks = weekly_crude_balance(records)
    assert [w["week_ending"] for w in weeks] == ["2026-11-27", "2026-12-04"]


def test_a_wrong_unit_is_refused():
    bad = dict(rec("imports", "2026-12-04", 6444), unit="barrels per day")
    with pytest.raises(ValueError, match="unit"):
        weekly_crude_balance([r for r in two_weeks() if r["series_id"] != "PET.WCRIMUS2.W"] + [bad])


# --- The Strategic Petroleum Reserve ---------------------------------------------
# SPR barrels released into the market are not production or imports, so a
# release shows up as a commercial build the flows do not explain.


def with_spr():
    return two_weeks() + [
        rec("spr_stocks", "2026-11-27", 270458),
        rec("spr_stocks", "2026-12-04", 267072),
    ]


def test_the_spr_change_is_added_to_the_reported_change():
    [week] = weekly_crude_balance(with_spr())
    # 267072 - 270458
    assert week["spr_stock_change_kbbl"] == -3386
    # commercial 2361 plus SPR -3386
    assert week["total_stock_change_kbbl"] == -1025
    # total -1025 minus implied -2247
    assert week["unexplained_incl_spr_kbbl"] == 1222
    # the commercial-only figures are unchanged
    assert week["unexplained_kbbl"] == 4608
    assert "ev_PET_WCSSTUS1_W_20261204_first_release" in week["records"]
    assert "ev_PET_WCSSTUS1_W_20261127_first_release" in week["records"]


def test_without_both_spr_weeks_the_spr_figures_are_none_and_the_week_stays():
    records = [r for r in with_spr() if r["record_id"] != "ev_PET_WCSSTUS1_W_20261127_first_release"]
    [week] = weekly_crude_balance(records)
    assert week["spr_stock_change_kbbl"] is None
    assert week["total_stock_change_kbbl"] is None
    assert week["unexplained_incl_spr_kbbl"] is None
    assert week["unexplained_kbbl"] == 4608
    assert not any("WCSSTUS1" in r for r in week["records"])


def test_spr_stocks_in_a_wrong_unit_are_refused():
    bad = dict(rec("spr_stocks", "2026-12-04", 267072), unit="barrels")
    with pytest.raises(ValueError, match="unit"):
        weekly_crude_balance(two_weeks() + [bad])
