"""Tests for leaving disrupted weeks out of the seasonal figures (E2b-2b).
Written before the code.

Ask Ray, 2026-12-10 (ray_080a131fb7): hurricanes and outages distort the
same-season baseline, so the weeks they touch come out under fixed rules
(core/disruptions.py), decided before looking at the stock outcome. Cushing
figures use Cushing exclusions and PADD 3 figures use Gulf Coast ones. A
four-week figure is out if any of its four weeks is out. The current week's
actual value is never dropped: a disruption now is news, not noise. Both
versions are shown side by side, and code flags when they disagree.
"""
from datetime import date, timedelta

import pytest

from core.calcs import (
    regional_disruption_check,
    regional_disruption_sensitivity,
    regional_seasonal,
    regional_seasonal_backtest,
    regional_seasonal_surprise,
)
from tests.test_regional_backtest import summer_weeks
from tests.test_regional_seasonal import TARGET, history

NONE = {"cushing": {}, "gulf_coast": {}}


def imports_spike(day):
    # One prior-year week inside the window had a strange import figure.
    return 25000, 240000, 5000 if day == date(2025, 11, 28) else 900, 9800


def test_a_gulf_coast_exclusion_leaves_the_week_out_of_the_padd3_baseline():
    records = history(TARGET, 1, imports_spike)
    every = regional_seasonal(records, years=(1,))
    assert every["metrics"]["padd3_imports_kbd"]["baselines"]["1y"]["n"] == 5
    assert every["metrics"]["padd3_imports_kbd"]["baselines"]["1y"]["mean"] == 1720
    assert "disruptions" not in every  # nothing passed, payload unchanged

    removed = regional_seasonal(records, years=(1,), excluded={"gulf_coast": {"2025-11-28": ["dis_2025_001"]}})
    base = removed["metrics"]["padd3_imports_kbd"]["baselines"]["1y"]
    assert base["n"] == 4
    assert base["mean"] == 900
    assert removed["disruptions"] == {"excluded_weeks": {"cushing": 0, "gulf_coast": 1}, "latest_week": {}}


def test_a_cushing_exclusion_does_not_touch_padd3_figures():
    records = history(TARGET, 1, imports_spike)
    removed = regional_seasonal(records, years=(1,), excluded={"cushing": {"2025-11-28": ["dis_2025_002"]}})
    assert removed["metrics"]["padd3_imports_kbd"]["baselines"]["1y"]["n"] == 5
    assert removed["metrics"]["cushing_change_kbbl"]["baselines"]["1y"]["n"] == 4


def test_a_four_week_figure_is_out_if_any_of_its_weeks_is_out():
    # Window one year back: Fridays 21 Nov, 28 Nov, 5 Dec, 12 Dec, 19 Dec 2025.
    records = history(TARGET, 1, lambda day: (25000, 240000, 900, 9800))
    removed = regional_seasonal(records, years=(1,), excluded={"gulf_coast": {"2025-11-21": ["dis_2025_001"]}})
    metrics = removed["metrics"]
    assert metrics["padd3_change_kbbl"]["baselines"]["1y"]["n"] == 4
    # 21 Nov sits inside the four weeks ending 21 Nov, 28 Nov, 5 Dec and 12 Dec.
    assert metrics["padd3_change_4w_kbbl"]["baselines"]["1y"]["n"] == 1
    assert metrics["cushing_change_4w_kbbl"]["baselines"]["1y"]["n"] == 5


def test_the_latest_actual_is_kept_and_its_disruption_named():
    records = history(TARGET, 1, imports_spike)
    removed = regional_seasonal(records, years=(1,), excluded={"gulf_coast": {TARGET.isoformat(): ["dis_2026_001"]}})
    assert removed["metrics"]["padd3_imports_kbd"]["actual"] == 900
    assert removed["metrics"]["padd3_change_4w_kbbl"]["actual"] == 0
    assert removed["disruptions"]["latest_week"] == {"gulf_coast": ["dis_2026_001"]}


def test_an_unknown_location_is_refused():
    records = history(TARGET, 1, imports_spike)
    with pytest.raises(ValueError):
        regional_seasonal(records, excluded={"midwest": {}})


def test_the_backtest_skips_disrupted_targets_and_baseline_weeks():
    records = summer_weeks(2020, 2023, lambda day: 900)
    every = regional_seasonal_backtest(records, years=(1,), min_weeks=1)
    removed = regional_seasonal_backtest(records, years=(1,), min_weeks=1,
                                         excluded={"gulf_coast": {"2022-06-03": ["dis_2022_001"]}})
    weeks = lambda result, metric: result["metrics"][metric]["by_span"]["1y"]["weeks"]
    assert weeks(removed, "padd3_imports_kbd") == weeks(every, "padd3_imports_kbd") - 1
    assert weeks(removed, "cushing_change_kbbl") == weeks(every, "cushing_change_kbbl")
    assert removed["disruptions"]["excluded_weeks"] == {"cushing": 0, "gulf_coast": 1}


def padd3_bumps(*days):
    """PADD 3 stocks rise 50 a week, plus 5000 in each week listed."""
    start = TARGET.replace(year=TARGET.year - 2)

    def values(day):
        weeks = (day - start).days // 7
        extra = 5000 * sum(1 for bump in days if day >= bump)
        return 25000, 200000 + 50 * weeks + extra, 900, 9800

    return values


def test_the_surprise_baseline_drops_disrupted_weeks_but_keeps_the_actual():
    records = history(TARGET, 1, padd3_bumps(date(2025, 11, 28)))
    every = regional_seasonal_surprise(records, years=(1,))
    removed = regional_seasonal_surprise(records, years=(1,), excluded={"gulf_coast": {"2025-11-28": ["dis_2025_001"]}})
    # Every one of the last four weeks has 28 Nov 2025 in its window.
    assert every["metrics"]["padd3_change_kbbl"]["4w"]["surprise"]["1y"]["mean"] == -4000
    assert removed["metrics"]["padd3_change_kbbl"]["4w"]["surprise"]["1y"]["mean"] == 0
    assert removed["metrics"]["padd3_change_kbbl"]["4w"]["actual"] == 200
    assert removed["disruptions"]["weeks_summed"] == {}

    recent = regional_seasonal_surprise(records, years=(1,), excluded={"gulf_coast": {"2026-11-27": ["dis_2026_001"]}})
    assert recent["metrics"]["padd3_change_kbbl"]["4w"]["actual"] == 200
    assert recent["disruptions"]["weeks_summed"] == {"gulf_coast": {"2026-11-27": ["dis_2026_001"]}}


def test_the_check_puts_both_versions_side_by_side_and_flags_gaps():
    bumps = (date(2025, 11, 21), date(2025, 11, 28), date(2025, 12, 5))
    records = history(TARGET, 2, padd3_bumps(*bumps))
    excluded = {"gulf_coast": {day.isoformat(): ["dis_2025_001"] for day in bumps}}
    check = regional_disruption_check(records, excluded, years=(1,), min_weeks=1)
    assert check["week_ending"] == TARGET.isoformat()
    assert check["excluded_weeks"] == {"cushing": 0, "gulf_coast": 3}

    seasonal = check["seasonal"]["padd3_change_kbbl"]["1y"]
    assert seasonal["all_weeks"]["n"] == 5 and seasonal["removed"]["n"] == 2
    assert seasonal["all_weeks"]["mean"] == 3050 and seasonal["removed"]["mean"] == 50
    assert seasonal["large_gap"] is True
    assert check["seasonal"]["cushing_change_kbbl"]["1y"]["large_gap"] is False

    every = regional_seasonal_surprise(records, years=(1,),
                                       backtest=regional_seasonal_backtest(records, years=(1,), min_weeks=1))
    surprise = check["surprise"]["padd3_change_kbbl"]
    assert surprise["4w"]["all_weeks"] == every["metrics"]["padd3_change_kbbl"]["chosen"]["4w"]
    assert surprise["4w"]["removed"] == 0
    assert surprise["4w"]["large_gap"] is True
    assert check["surprise"]["cushing_change_kbbl"]["4w"]["large_gap"] is False

    backtest = check["backtest"]["padd3_change_kbbl"]
    assert set(backtest) == {"all_weeks", "removed", "pick_differs"}
    assert backtest["removed"]["span"] == "1y"

    assert "seasonal padd3_change_kbbl 1y" in check["large_gaps"]
    assert "surprise padd3_change_kbbl 4w" in check["large_gaps"]
    assert not any("cushing" in gap for gap in check["large_gaps"])
    assert len(check["records"]) < 20


def test_the_check_with_nothing_excluded_is_short():
    records = history(TARGET, 1, imports_spike)
    check = regional_disruption_check(records, NONE, years=(1,))
    assert check["excluded_weeks"] == {"cushing": 0, "gulf_coast": 0}
    assert check["seasonal"] is None and check["backtest"] is None and check["surprise"] is None
    assert check["large_gaps"] == []
    assert regional_disruption_check([], NONE) is None


# --- E2b-2d: sensitivity ---------------------------------------------------

def test_sensitivity_shows_each_scenario_and_lists_what_moves():
    bumps = (date(2025, 11, 21), date(2025, 11, 28), date(2025, 12, 5))
    records = history(TARGET, 2, padd3_bumps(*bumps))
    removed = {"gulf_coast": {day.isoformat(): ["dis_2025_001"] for day in bumps}}
    scenarios = {"nothing": NONE, "storms": removed, "same_storms": removed}
    result = regional_disruption_sensitivity(records, scenarios, years=(1,), min_weeks=1)
    assert result["week_ending"] == TARGET.isoformat()
    names = result["scenarios"]
    assert list(names) == ["all_weeks", "nothing", "storms", "same_storms"]
    # A scenario with nothing to remove, or the same weeks, is not repeated.
    assert names["nothing"] == {"excluded_weeks": {"cushing": 0, "gulf_coast": 0}, "same_as": "all_weeks"}
    assert names["same_storms"]["same_as"] == "storms"
    assert "surprise" not in names["same_storms"]

    every = regional_seasonal(records, years=(1,))
    assert names["all_weeks"]["seasonal"]["padd3_change_kbbl"]["1y"] == \
        every["metrics"]["padd3_change_kbbl"]["baselines"]["1y"]["deviation_in_stdevs"]
    storms = names["storms"]
    assert storms["same_as"] is None
    assert storms["excluded_weeks"] == {"cushing": 0, "gulf_coast": 3}
    assert storms["chosen"]["padd3_change_kbbl"] == "1y mean"
    assert storms["surprise"]["padd3_change_kbbl"]["4w"] == 0

    assert "surprise padd3_change_kbbl 4w" in result["sensitive"]
    assert not any("cushing" in figure for figure in result["sensitive"])
    assert len(result["records"]) < 20


def test_sensitivity_with_every_scenario_empty_is_short():
    records = history(TARGET, 1, imports_spike)
    result = regional_disruption_sensitivity(records, {"confirmed": NONE}, years=(1,))
    assert list(result["scenarios"]) == ["all_weeks", "confirmed"]
    assert result["scenarios"]["confirmed"]["same_as"] == "all_weeks"
    assert result["sensitive"] == []
    assert regional_disruption_sensitivity([], {"confirmed": NONE}) is None
