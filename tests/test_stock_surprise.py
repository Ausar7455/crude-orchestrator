"""Tests for core.calcs.weekly_stock_surprise. Written before the code.

All values are US commercial crude stock changes in thousand barrels; a
negative surprise means a bigger draw (or smaller build) than expected.
"""
from core.calcs import weekly_stock_surprise
from tests.test_crude_balance import rec


def estimate(figure, week, value, published_at="2026-12-08T22:05:00Z"):
    record_id, series = {
        "api": ("ev_API_WSR_CRUDE_", "API.WSR.CRUDE_STOCK_CHANGE"),
        "consensus": ("ev_CONSENSUS_EIA_CRUDE_", "CONSENSUS.PET.WCESTUS1.W.CHANGE"),
    }[figure]
    return {
        "record_id": record_id + week.replace("-", ""),
        "series_id": series,
        "value": value,
        "unit": "thousand barrels",
        "observation_period": {"start": "2026-11-28", "end": week},
        "published_at": published_at,
    }


def test_before_eia_only_the_api_surprise_exists():
    [week] = weekly_stock_surprise([
        estimate("api", "2026-12-04", -2100),
        estimate("consensus", "2026-12-04", -1500),
    ])
    assert week["week_ending"] == "2026-12-04"
    assert week["api_minus_consensus_kbbl"] == -600
    assert week["eia_change_kbbl"] is None
    assert week["eia_minus_consensus_kbbl"] is None
    assert week["eia_minus_api_kbbl"] is None
    assert week["records"] == ["ev_API_WSR_CRUDE_20261204", "ev_CONSENSUS_EIA_CRUDE_20261204"]


def test_after_eia_all_three_surprises_exist():
    [week] = weekly_stock_surprise([
        estimate("api", "2026-12-04", -2100),
        estimate("consensus", "2026-12-04", -1500),
        rec("stocks", "2026-11-27", 422194),
        rec("stocks", "2026-12-04", 424555),
    ])
    assert week["eia_change_kbbl"] == 2361
    assert week["eia_minus_consensus_kbbl"] == 3861
    assert week["eia_minus_api_kbbl"] == 4461
    assert len(week["records"]) == 4


def test_a_week_with_only_the_api_figure_has_no_consensus_surprise():
    [week] = weekly_stock_surprise([estimate("api", "2026-12-04", -2100)])
    assert week["api_kbbl"] == -2100
    assert week["consensus_kbbl"] is None
    assert week["api_minus_consensus_kbbl"] is None


def test_weeks_without_an_estimate_are_left_out():
    assert weekly_stock_surprise([rec("stocks", "2026-11-27", 422194), rec("stocks", "2026-12-04", 424555)]) == []
