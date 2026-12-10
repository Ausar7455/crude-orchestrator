"""Tests for core.calcs.regional_seasonal_backtest and regional_seasonal_surprise.
Written before the code.

Ask Ray, 2026-12-10 (ray_b193674462): choose the seasonal method by rolling
out-of-sample forecasting. Every past week is a target; its expected value
comes only from earlier years; the errors say which estimator (mean, median,
trimmed mean) and which span (5 or 10 years) forecast best. Code picks the
winner, never a model. The surprise sums actual minus expected weekly stock
changes over the last three and four weeks.
"""
from datetime import date, timedelta

import pytest

from core.calcs import regional_seasonal_backtest, regional_seasonal_surprise
from tests.test_regional_crude import week
from tests.test_regional_seasonal import history


def summer_weeks(first_year, last_year, imports_for):
    """Only the Fridays of June and July, so no window crosses a new year."""
    out = []
    for year in range(first_year, last_year + 1):
        day = date(year, 6, 1)
        day += timedelta(days=(4 - day.weekday()) % 7)
        while day.month in (6, 7):
            out += week(day.isoformat(), 25000, 240000, imports_for(day), 9800)
            day += timedelta(days=7)
    return out


def alternating(day):
    return 1000 if day.year % 2 == 0 else 800


def summer_count(year):
    day = date(year, 6, 1)
    day += timedelta(days=(4 - day.weekday()) % 7)
    return sum(1 for k in range(10) if (day + timedelta(days=7 * k)).month in (6, 7))


def test_nothing_without_regional_weeks():
    assert regional_seasonal_backtest([]) is None
    assert regional_seasonal_surprise([]) is None


def test_a_steady_history_forecasts_without_error():
    records = summer_weeks(2020, 2023, lambda day: 900)
    result = regional_seasonal_backtest(records, years=(1, 2), min_weeks=1)
    spans = result["metrics"]["padd3_imports_kbd"]["by_span"]
    for span in ("1y", "2y"):
        for estimator in ("mean", "median", "trimmed_mean"):
            assert spans[span][estimator] == {"bias": 0, "mae": 0, "rmse": 0}


def test_errors_use_only_earlier_years_and_full_spans():
    # Imports alternate by year: 1000 in even years, 800 in odd ones.
    records = summer_weeks(2020, 2024, alternating)
    result = regional_seasonal_backtest(records, years=(1, 2), min_weeks=1)
    imports = result["metrics"]["padd3_imports_kbd"]
    one, two = imports["by_span"]["1y"], imports["by_span"]["2y"]
    # 1y: targets 2021-2024 (2020 has no earlier year), each off by 200.
    assert one["weeks"] == sum(summer_count(y) for y in range(2021, 2025))
    assert one["mean"]["mae"] == 200 and one["mean"]["rmse"] == 200
    signed = sum(200 * (1 if y % 2 == 0 else -1) * summer_count(y) for y in range(2021, 2025))
    assert one["mean"]["bias"] == round(signed / one["weeks"], 1)
    # 2y: targets 2022-2024 only (2021 has one earlier year, not two). The
    # two prior years average 900, so each target is off by 100.
    assert two["weeks"] == sum(summer_count(y) for y in range(2022, 2025))
    for estimator in ("mean", "median", "trimmed_mean"):
        assert two[estimator]["mae"] == 100


def test_spans_are_compared_on_the_same_targets_and_code_picks_the_best():
    records = summer_weeks(2020, 2024, alternating)
    result = regional_seasonal_backtest(records, years=(1, 2), min_weeks=1)
    imports = result["metrics"]["padd3_imports_kbd"]
    same = imports["same_targets"]
    assert same["weeks"] == sum(summer_count(y) for y in range(2022, 2025))
    assert same["1y"]["mean"]["mae"] == 200
    assert same["2y"]["mean"]["mae"] == 100
    # Ties go to the first estimator in order: mean, median, trimmed mean.
    assert imports["chosen"] == {"span": "2y", "estimator": "mean", "mae": 100, "weeks": same["weeks"]}


def test_no_choice_on_too_few_weeks():
    records = summer_weeks(2020, 2024, alternating)
    result = regional_seasonal_backtest(records, years=(1, 2), min_weeks=1000)
    assert result["metrics"]["padd3_imports_kbd"]["chosen"] is None
    assert result["min_weeks"] == 1000


def test_metrics_without_values_have_no_weeks():
    # Summer-only history: the four-week stock change needs a week four
    # weeks before, which June's first Fridays lack, so fewer weeks count.
    records = summer_weeks(2020, 2022, lambda day: 900)
    result = regional_seasonal_backtest(records, years=(1,), min_weeks=1)
    weekly = result["metrics"]["cushing_change_kbbl"]["by_span"]["1y"]["weeks"]
    four = result["metrics"]["cushing_change_4w_kbbl"]["by_span"]["1y"]["weeks"]
    assert 0 < four < weekly


def test_only_the_latest_week_records_are_cited():
    records = summer_weeks(2020, 2022, lambda day: 900)
    result = regional_seasonal_backtest(records, years=(1,), min_weeks=1)
    assert 0 < len(result["records"]) < 20
    assert result["last_target"] < "2022-08-01"


def test_years_must_be_positive():
    with pytest.raises(ValueError):
        regional_seasonal_backtest(summer_weeks(2020, 2021, alternating), years=(0,))


TARGET = date(2026, 12, 4)


def steady_then_faster(target):
    """Cushing falls 100 a week and PADD 3 rises 50, until the last four
    weeks, when Cushing falls 300 a week and PADD 3 rises 250."""
    state = {"cushing": 30000, "padd3": 200000}
    recent = target - timedelta(days=28)

    def values(day):
        fast = day > recent
        state["cushing"] -= 300 if fast else 100
        state["padd3"] += 250 if fast else 50
        return state["cushing"], state["padd3"], 900, 9800

    return values


def test_surprise_sums_actual_minus_expected_over_three_and_four_weeks():
    records = history(TARGET, 2, steady_then_faster(TARGET))
    result = regional_seasonal_surprise(records, years=(1, 2))
    assert result["week_ending"] == TARGET.isoformat()
    cushing = result["metrics"]["cushing_change_kbbl"]
    padd3 = result["metrics"]["padd3_change_kbbl"]
    assert cushing["3w"]["actual"] == -900
    assert cushing["4w"]["actual"] == -1200
    for span in ("1y", "2y"):
        for estimator in ("mean", "median", "trimmed_mean"):
            assert cushing["3w"]["surprise"][span][estimator] == -600
            assert cushing["4w"]["surprise"][span][estimator] == -800
            assert padd3["3w"]["surprise"][span][estimator] == 600
            assert padd3["4w"]["surprise"][span][estimator] == 800


def test_surprise_reports_the_backtest_choice():
    records = history(TARGET, 2, steady_then_faster(TARGET))
    backtest = regional_seasonal_backtest(records, years=(1, 2), min_weeks=1)
    result = regional_seasonal_surprise(records, years=(1, 2), backtest=backtest)
    chosen = backtest["metrics"]["cushing_change_kbbl"]["chosen"]
    cushing = result["metrics"]["cushing_change_kbbl"]
    assert cushing["chosen"]["span"] == chosen["span"]
    assert cushing["chosen"]["estimator"] == chosen["estimator"]
    assert cushing["chosen"]["3w"] == cushing["3w"]["surprise"][chosen["span"]][chosen["estimator"]]
    assert cushing["chosen"]["4w"] == cushing["4w"]["surprise"][chosen["span"]][chosen["estimator"]]


def test_surprise_without_a_choice_says_so():
    records = history(TARGET, 2, steady_then_faster(TARGET))
    result = regional_seasonal_surprise(records, years=(1, 2))  # default min_weeks
    assert result["metrics"]["cushing_change_kbbl"]["chosen"] is None


def test_surprise_needs_every_week_and_an_earlier_year():
    # Only this year: no earlier year to compare with.
    records = []
    day = TARGET - timedelta(days=70)
    while day <= TARGET:
        records += week(day.isoformat(), 25000, 240000, 900, 9800)
        day += timedelta(days=7)
    result = regional_seasonal_surprise(records, years=(1,))
    assert result["metrics"]["cushing_change_kbbl"]["3w"]["surprise"]["1y"]["mean"] is None
    # A missing week inside the four: no four-week sum.
    gap = TARGET - timedelta(days=14)
    records = [r for r in history(TARGET, 1, steady_then_faster(TARGET))
               if r["observation_period"]["end"] != gap.isoformat()]
    result = regional_seasonal_surprise(records, years=(1,))
    assert result["metrics"]["cushing_change_kbbl"]["4w"]["actual"] is None
    assert result["metrics"]["cushing_change_kbbl"]["4w"]["surprise"]["1y"]["mean"] is None


def test_a_long_history_runs_quickly():
    import time
    records = history(TARGET, 20, lambda day: (25000, 240000, 900, 9800))
    start = time.perf_counter()
    backtest = regional_seasonal_backtest(records)
    regional_seasonal_surprise(records, backtest=backtest)
    assert time.perf_counter() - start < 5
    assert backtest["metrics"]["padd3_imports_kbd"]["same_targets"]["weeks"] > 400
