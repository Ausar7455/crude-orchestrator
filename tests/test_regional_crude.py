"""Tests for core.calcs.weekly_regional_crude. Written before the code.

Ask Ray, 2026-12-10: SPR sour barrels land on the Gulf Coast (PADD 3); they reach
Cushing, the WTI delivery point, only by displacing barrels that would have been
drawn from there. Gulf Coast imports and refinery runs show the other places the
barrels can go. This calculation lines the four series up week by week with
their week-on-week changes; it does not say which way the barrels went.
"""
import pytest

from core.calcs import weekly_regional_crude

SERIES = {
    "cushing": ("PET.W_EPC0_SAX_YCUOK_MBBL.W", "thousand barrels"),
    "stocks": ("PET.WCESTP31.W", "thousand barrels"),
    "imports": ("PET.WCEIMP32.W", "thousand b/d"),
    "runs": ("PET.WCRRIP32.W", "thousand b/d"),
}


def rec(kind, week, value, published_at=None, unit=None):
    series_id, default_unit = SERIES[kind]
    return {
        "record_id": f"ev_{series_id.replace('.', '_')}_{week.replace('-', '')}",
        "series_id": series_id,
        "value": value,
        "unit": unit or default_unit,
        "observation_period": {"start": week, "end": week},
        "published_at": published_at or f"{week}T15:30:00Z",
    }


def week(day, cushing, stocks, imports, runs):
    return [rec("cushing", day, cushing), rec("stocks", day, stocks),
            rec("imports", day, imports), rec("runs", day, runs)]


def test_levels_and_week_on_week_changes():
    rows = weekly_regional_crude(
        week("2026-11-27", 25023, 237861, 737, 9905) + week("2026-12-04", 24491, 243879, 1139, 9858)
    )
    assert [r["week_ending"] for r in rows] == ["2026-11-27", "2026-12-04"]
    first, last = rows
    assert first["cushing_change_kbbl"] is None  # no week before it
    assert last["cushing_stocks_kbbl"] == 24491
    assert last["cushing_change_kbbl"] == -532  # 24491 - 25023
    assert last["padd3_stocks_kbbl"] == 243879
    assert last["padd3_change_kbbl"] == 6018  # 243879 - 237861
    assert last["padd3_imports_kbd"] == 1139
    assert last["padd3_imports_change_kbd"] == 402  # 1139 - 737
    assert last["padd3_refinery_input_kbd"] == 9858
    assert last["padd3_refinery_input_change_kbd"] == -47  # 9858 - 9905
    assert sorted(last["records"]) == sorted(
        r["record_id"] for r in week("2026-11-27", 0, 0, 0, 0) + week("2026-12-04", 0, 0, 0, 0)
    )
    assert len(first["records"]) == 4


def test_a_week_missing_any_series_is_left_out():
    records = week("2026-12-04", 24491, 243879, 1139, 9858)[:3]
    assert weekly_regional_crude(records) == []


def test_a_gap_week_leaves_the_changes_empty():
    rows = weekly_regional_crude(
        week("2026-11-20", 25500, 236000, 800, 9900) + week("2026-12-04", 24491, 243879, 1139, 9858)
    )
    assert rows[-1]["padd3_change_kbbl"] is None
    assert rows[-1]["padd3_imports_change_kbd"] is None


def test_the_latest_publication_wins():
    records = week("2026-12-04", 24491, 243879, 1139, 9858)
    records.append(rec("cushing", "2026-12-04", 24600, published_at="2026-12-10T15:30:00Z"))
    [row] = weekly_regional_crude(records)
    assert row["cushing_stocks_kbbl"] == 24600


def test_other_series_are_ignored_and_a_wrong_unit_is_refused():
    other = {**rec("stocks", "2026-12-04", 1), "series_id": "PET.WCESTUS1.W"}
    assert weekly_regional_crude([other]) == []
    with pytest.raises(ValueError):
        weekly_regional_crude([rec("imports", "2026-12-04", 1139, unit="thousand barrels")])
