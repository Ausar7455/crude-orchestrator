"""Tests for core.calcs.regional_year_end (E2c). Written before the code.

Ask Ray (ray_d18c792ec3): the late-November to December 31 Gulf Coast stock
draw is tax-driven and stays in the seasonal baseline; a Dec-31-aligned
year-end window is the better way to judge it. Each season is lined up on its
year-end week (the Friday from December 25 to 31): the start is five weeks
before it (a Friday from November 20 to 26) and the January rebuild runs four
weeks after it. Prior seasons are compared week by week from the year-end.
"""
from datetime import date, timedelta

import pytest

from core.calcs import regional_year_end
from tests.test_regional_crude import week


def year_end_friday(season):
    day = date(season, 12, 25)
    return day + timedelta(days=(4 - day.weekday()) % 7)


def weeks_from_year_end(day):
    """(season, k) for a Friday: k weeks after the year-end week (negative before)."""
    season = day.year if day.month >= 7 else day.year - 1
    return season, (day - year_end_friday(season)).days // 7


def history(first, last, value_for):
    """Every Friday from `first` to `last`; value_for(season, k) -> (cushing, padd3)."""
    day = first + timedelta(days=(4 - first.weekday()) % 7)
    out = []
    while day <= last:
        season, k = weeks_from_year_end(day)
        cushing, padd3 = value_for(season, k)
        out += week(day.isoformat(), cushing, padd3, 900, 9800)
        day += timedelta(days=7)
    return out


def draw_then_rebuild(draw=1000, rebuild=800):
    """PADD 3 draws `draw` a week for five weeks to the year-end, then rebuilds."""
    def value_for(season, k):
        if -5 <= k <= 0:
            padd3 = 250000 - draw * (k + 5)
        elif 1 <= k <= 4:
            padd3 = 250000 - draw * 5 + rebuild * k
        else:
            padd3 = 250000
        return 25000, padd3
    return value_for


LATEST = date(2026, 12, 4)  # three weeks before the year-end week, 2026-12-25


def test_the_calendar_helpers_line_up():
    assert year_end_friday(2026) == date(2026, 12, 25)
    assert weeks_from_year_end(LATEST) == (2026, -3)
    assert weeks_from_year_end(date(2027, 1, 8)) == (2026, 2)


def test_nothing_without_regional_weeks():
    assert regional_year_end([]) is None


def test_nothing_outside_the_year_end_window():
    records = history(date(2016, 1, 1), date(2026, 10, 2), draw_then_rebuild())
    assert regional_year_end(records) is None
    # The start week itself has no change to measure yet.
    assert regional_year_end(history(date(2016, 1, 1), date(2026, 11, 20), draw_then_rebuild())) is None
    # Five weeks after the year-end the window is over.
    assert regional_year_end(history(date(2016, 1, 1), date(2027, 1, 29), draw_then_rebuild())) is None


def test_the_path_so_far_against_prior_seasons():
    records = history(date(2015, 10, 2), LATEST, draw_then_rebuild())
    result = regional_year_end(records)
    assert result["week_ending"] == "2026-12-04"
    assert result["season"] == 2026
    assert result["start_week"] == "2026-11-20"
    assert result["year_end_week"] == "2026-12-25"
    assert result["weeks_from_year_end"] == -3
    assert result["phase"] == "draw"

    padd3 = result["locations"]["padd3"]
    assert [p["week_ending"] for p in padd3["path"]] == ["2026-11-27", "2026-12-04"]
    assert [p["weeks_from_year_end"] for p in padd3["path"]] == [-4, -3]
    assert [p["change_kbbl"] for p in padd3["path"]] == [-1000, -2000]
    now = padd3["path"][-1]["baselines"]
    assert now["5y"] == {
        "n": 5, "seasons": [2021, 2022, 2023, 2024, 2025],
        "median": -2000, "min": -2000, "max": -2000, "deviation_from_median": 0,
        "position": "within_range",
    }
    assert now["10y"]["n"] == 10
    assert now["10y"]["seasons"][0] == 2016

    # Whole-season figures: not known yet this season, known for prior ones.
    assert padd3["draw_to_year_end"]["actual"] is None
    assert padd3["draw_to_year_end"]["baselines"]["5y"]["position"] is None  # no actual yet
    assert padd3["draw_to_year_end"]["baselines"]["5y"]["median"] == -5000
    assert padd3["january_rebuild"]["actual"] is None
    assert padd3["january_rebuild"]["baselines"]["10y"]["median"] == 3200

    cushing = result["locations"]["cushing"]
    assert [p["change_kbbl"] for p in cushing["path"]] == [0, 0]
    assert "disruptions" not in result
    assert 0 < len(result["records"]) < 40  # start and latest week, not the history


def test_median_and_range_across_seasons():
    # Prior season s draws 1000, 2000 or 3000 a week depending on s % 3; this one 3000.
    def value_for(season, k):
        draw = 3000 if season == 2026 else 1000 * (1 + season % 3)
        return draw_then_rebuild(draw=draw)(season, k)

    records = history(date(2020, 10, 2), LATEST, value_for)
    now = regional_year_end(records)["locations"]["padd3"]["path"][-1]
    # Two weeks in, seasons 2021..2025 (draws 3000, 1000, 2000, 3000, 1000 a week)
    # stand at -6000, -2000, -4000, -6000, -2000.
    five = now["baselines"]["5y"]
    assert five["n"] == 5
    assert (five["median"], five["min"], five["max"]) == (-4000, -6000, -2000)
    # This season stands at -6000, 2000 below the median.
    assert now["change_kbbl"] == -6000
    assert five["deviation_from_median"] == -2000
    assert five["position"] == "within_range"  # min is -6000, so not below
    path = regional_year_end(records)["locations"]["padd3"]["path"]
    assert path[0]["change_kbbl"] == -3000  # one week in; prior seasons -3000 to -1000
    assert path[0]["baselines"]["5y"]["position"] == "within_range"
    # The history starts in October 2020: six prior seasons.
    assert now["baselines"]["10y"]["n"] == 6


def test_the_rebuild_phase_knows_the_draw():
    records = history(date(2015, 10, 2), date(2027, 1, 8), draw_then_rebuild())
    result = regional_year_end(records)
    assert result["season"] == 2026
    assert result["weeks_from_year_end"] == 2
    assert result["phase"] == "rebuild"
    padd3 = result["locations"]["padd3"]
    assert [p["weeks_from_year_end"] for p in padd3["path"]] == [-4, -3, -2, -1, 0, 1, 2]
    assert padd3["path"][-1]["change_kbbl"] == -3400  # -5000 then +800 twice
    assert padd3["draw_to_year_end"]["actual"] == -5000
    assert padd3["draw_to_year_end"]["baselines"]["5y"]["deviation_from_median"] == 0
    assert padd3["january_rebuild"]["actual"] is None  # four weeks not over yet


def test_a_season_without_its_start_week_is_left_out():
    records = [r for r in history(date(2015, 10, 2), LATEST, draw_then_rebuild())
               if r["observation_period"]["end"] != "2024-11-22"]  # season 2024's start
    now = regional_year_end(records)["locations"]["padd3"]["path"][-1]["baselines"]["5y"]
    assert now["n"] == 4
    assert 2024 not in now["seasons"]


def test_disrupted_prior_weeks_leave_the_season_out_from_then_on():
    records = history(date(2015, 10, 2), date(2027, 1, 8), draw_then_rebuild())
    excluded = {"gulf_coast": {"2025-12-12": ["dis_x"], "2026-12-04": ["dis_now"]}}
    result = regional_year_end(records, excluded=excluded)
    padd3 = result["locations"]["padd3"]
    by_k = {p["weeks_from_year_end"]: p["baselines"]["5y"] for p in padd3["path"]}
    # 2025-12-12 is season 2025's week -2: weeks -4 and -3 still count it.
    assert 2025 in by_k[-3]["seasons"]
    assert 2025 not in by_k[-2]["seasons"]
    assert by_k[-2]["n"] == 4
    assert 2025 not in padd3["draw_to_year_end"]["baselines"]["5y"]["seasons"]
    # The January rebuild starts after the year-end week, so it is untouched.
    assert 2025 in padd3["january_rebuild"]["baselines"]["5y"]["seasons"]
    # Cushing figures ignore Gulf Coast exclusions.
    assert result["locations"]["cushing"]["path"][-1]["baselines"]["5y"]["n"] == 5
    # This season's actual is kept, and the disruption in it is named.
    assert padd3["draw_to_year_end"]["actual"] == -5000
    assert result["disruptions"]["excluded_weeks"] == {"cushing": 0, "gulf_coast": 2}
    assert result["disruptions"]["this_season"] == {"gulf_coast": {"2026-12-04": ["dis_now"]}}


def test_bad_arguments_are_refused():
    records = history(date(2020, 10, 2), LATEST, draw_then_rebuild())
    with pytest.raises(ValueError):
        regional_year_end(records, years=(0,))
    with pytest.raises(ValueError):
        regional_year_end(records, excluded={"rotterdam": {}})


def test_position_says_when_this_season_is_outside_the_range():
    def value_for(season, k):
        return draw_then_rebuild(draw=-500 if season == 2026 else 1000)(season, k)  # 2026 builds

    padd3 = regional_year_end(history(date(2015, 10, 2), LATEST, value_for))["locations"]["padd3"]
    assert padd3["path"][-1]["change_kbbl"] == 1000
    assert padd3["path"][-1]["baselines"]["5y"]["position"] == "above_range"

    def deeper(season, k):
        return draw_then_rebuild(draw=4000 if season == 2026 else 1000)(season, k)

    padd3 = regional_year_end(history(date(2015, 10, 2), LATEST, deeper))["locations"]["padd3"]
    assert padd3["path"][-1]["baselines"]["10y"]["position"] == "below_range"
