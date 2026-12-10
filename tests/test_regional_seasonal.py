"""Tests for core.calcs.regional_seasonal. Written before the code.

Ask Ray, 2026-12-10 (ray_b193674462): one same-week average over five years is
only five numbers. Use a calendar window around the target week (about two
weeks either side) in each prior year, compare the mean with the median or a
trimmed mean, and try five years and a longer history. No curve variables.
This says whether a figure is seasonally unusual; it does not say whether it
was a fundamental surprise.
"""
from datetime import date, timedelta

import pytest

from core.calcs import regional_seasonal
from tests.test_regional_crude import week


def fridays_near(day, years_back):
    """The Fridays within 17 days of `day` shifted back `years_back` years."""
    centre = day.replace(year=day.year - years_back)
    out = []
    for offset in range(-17, 18):
        d = centre + timedelta(days=offset)
        if d.weekday() == 4:
            out.append(d)
    return out


def history(target, years, value_for):
    """Every Friday from `years` years before target up to target, four series each.

    value_for(day) -> (cushing, padd3_stocks, imports, runs).
    """
    start = target.replace(year=target.year - years) - timedelta(days=60)
    day = start + timedelta(days=(4 - start.weekday()) % 7)
    out = []
    while day <= target:
        out += week(day.isoformat(), *value_for(day))
        day += timedelta(days=7)
    return out


TARGET = date(2026, 12, 4)


def test_nothing_without_regional_weeks():
    assert regional_seasonal([]) is None


def test_the_window_is_five_fridays_in_each_prior_year():
    for k in range(1, 11):
        assert len(fridays_near(TARGET, k)) == 5


def test_levels_compare_with_the_same_window_in_prior_years():
    # Imports were 900 in every past week and 1100 this week.
    def values(day):
        imports = 1100 if day == TARGET else 900
        return 25000, 240000, imports, 9800

    result = regional_seasonal(history(TARGET, 10, values))
    assert result["week_ending"] == "2026-12-04"
    assert result["window_days"] == 17
    imports = result["metrics"]["padd3_imports_kbd"]
    assert imports["actual"] == 1100
    five = imports["baselines"]["5y"]
    assert five["n"] == 25  # five Fridays x five years
    assert five["years"] == 5
    assert (five["first_year"], five["last_year"]) == (2021, 2025)
    assert five["mean"] == five["median"] == five["trimmed_mean"] == 900
    assert five["stdev"] == 0
    assert five["deviation_from_mean"] == 200
    assert five["deviation_from_median"] == 200
    assert five["deviation_in_stdevs"] is None  # no spread to divide by
    ten = imports["baselines"]["10y"]
    assert ten["n"] == 50
    assert ten["first_year"] == 2016


def test_stock_changes_weekly_and_four_week_are_compared():
    # Cushing rises 100 a week in the past and falls 300 this week.
    def values(day):
        n = (day - date(2010, 1, 1)).days // 7
        cushing = 25000 + 100 * n
        if day == TARGET:
            cushing = 25000 + 100 * (n - 1) - 300
        return cushing, 240000, 900, 9800

    result = regional_seasonal(history(TARGET, 5, values), years=(5,))
    weekly = result["metrics"]["cushing_change_kbbl"]
    assert weekly["actual"] == -300
    assert weekly["baselines"]["5y"]["mean"] == 100
    assert weekly["baselines"]["5y"]["deviation_from_mean"] == -400
    four = result["metrics"]["cushing_change_4w_kbbl"]
    assert four["actual"] == 0  # three weeks of +100, then -300
    assert four["baselines"]["5y"]["median"] == 400
    assert set(result["metrics"]) == {
        "cushing_change_kbbl", "cushing_change_4w_kbbl",
        "padd3_change_kbbl", "padd3_change_4w_kbbl",
        "padd3_imports_kbd", "padd3_refinery_input_kbd",
    }


def test_mean_median_trimmed_mean_and_spread_on_uneven_values():
    # Runs vary by year: 9000 + 100*k in year k back; one wild week 5 years back.
    wild = fridays_near(TARGET, 5)[2]

    def values(day):
        k = TARGET.year - day.year
        runs = 9000 + 100 * k
        if day == wild:
            runs = 20000
        if day == TARGET:
            runs = 9500
        return 25000, 240000, 900, runs

    five = regional_seasonal(history(TARGET, 5, values), years=(5,))["metrics"]["padd3_refinery_input_kbd"]["baselines"]["5y"]
    values_seen = sorted([9000 + 100 * k for k in range(1, 6) for _ in range(5)])
    values_seen.remove(9500)
    values_seen.append(20000)
    values_seen.sort()
    import statistics

    assert five["n"] == 25
    assert five["mean"] == round(statistics.mean(values_seen), 1)
    assert five["median"] == statistics.median(values_seen)
    # 10% trimmed each side: two lowest and two highest of 25 dropped.
    assert five["trimmed_mean"] == round(statistics.mean(values_seen[2:-2]), 1)
    assert five["stdev"] == round(statistics.stdev(values_seen), 1)
    assert five["deviation_from_median"] == 9500 - statistics.median(values_seen)
    assert five["deviation_in_stdevs"] == round((9500 - statistics.mean(values_seen)) / statistics.stdev(values_seen), 1)


def test_a_short_history_says_how_many_years_it_had():
    result = regional_seasonal(history(TARGET, 2, lambda d: (25000, 240000, 900, 9800)))
    five = result["metrics"]["padd3_imports_kbd"]["baselines"]["5y"]
    assert five["years"] == 2
    assert five["n"] == 10


def test_no_prior_years_gives_empty_baselines():
    result = regional_seasonal(week("2026-11-27", 1, 2, 3, 4) + week("2026-12-04", 1, 2, 3, 4))
    base = result["metrics"]["padd3_imports_kbd"]["baselines"]["5y"]
    assert base["n"] == 0
    assert base["mean"] is None
    assert base["deviation_from_mean"] is None


def test_only_the_latest_week_records_are_cited():
    records = history(TARGET, 5, lambda d: (25000, 240000, 900, 9800))
    result = regional_seasonal(records)
    latest_ids = {r["record_id"] for r in week("2026-12-04", 0, 0, 0, 0)}
    assert latest_ids <= set(result["records"])
    assert len(result["records"]) < 20  # never the whole history


def test_years_must_be_positive():
    with pytest.raises(ValueError):
        regional_seasonal(week("2026-12-04", 1, 2, 3, 4), years=(0,))
