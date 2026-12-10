"""Tests for core.calcs.spr_delivery_pace. Written before the code.

The sale is made up: 10 million barrels delivered over December 2026 (31 days).
The SPR stock levels are EIA-style weekly figures in thousand barrels.
"""
import pytest

from core.calcs import spr_delivery_pace


def spr(week, value, published_at=None):
    return {
        "record_id": f"ev_PET_WCSSTUS1_W_{week.replace('-', '')}",
        "source": "EIA",
        "series_id": "PET.WCSSTUS1.W",
        "value": value,
        "unit": "thousand barrels",
        "observation_period": {"start": week, "end": week},
        "published_at": published_at or f"{week}T15:30:00Z",
    }


def volume(record_id="ev_DOE_SPR_2026_101", kbbl=10000, published_at="2026-11-15T20:00:00Z",
           series_id="DOE.SPR.SALE"):
    return {
        "record_id": record_id,
        "source": "DOE",
        "series_id": series_id,
        "observation_type": "quantity",
        "value": kbbl,
        "unit": "thousand barrels",
        "observation_period": {"start": "2026-12-01", "end": "2026-12-31"},
        "published_at": published_at,
    }


def sale(event_id="evt_2026_101", window="2026-12-01 to 2026-12-31", status="effective", sources=None):
    return {
        "event_id": event_id,
        "title": "DOE emergency sale of 10 million barrels",
        "instrument": "spr_release",
        "status": status,
        "expected_lags": {"delivery_window": window},
        "primary_sources": sources or ["ev_DOE_SPR_2026_101"],
    }


def stocks():
    return [spr("2026-11-20", 410900), spr("2026-11-27", 410000), spr("2026-12-04", 408800)]


def test_pace_shortfall_and_what_is_left_four_days_into_the_window():
    [row] = spr_delivery_pace(stocks() + [volume()], [sale()])
    assert row["event_id"] == "evt_2026_101"
    assert row["volume_kbbl"] == 10000
    assert (row["delivery_start"], row["delivery_end"]) == ("2026-12-01", "2026-12-31")
    assert row["window_days"] == 31
    # 10000 / 31
    assert row["expected_pace_kbd"] == 322.6
    assert row["latest_spr_week"] == "2026-12-04"
    assert row["phase"] == "in_window"
    # 1 to 4 December
    assert row["days_elapsed"] == 4
    # 10000 * 4 / 31
    assert row["expected_delivered_kbbl"] == 1290.3
    # the last week ending before 1 December
    assert row["baseline_week"] == "2026-11-27"
    # 410000 - 408800: barrels that left the SPR
    assert row["spr_draw_kbbl"] == 1200
    # 1200 / 4
    assert row["observed_pace_kbd"] == 300.0
    # 1290.3 - 1200: positive means behind the schedule
    assert row["shortfall_kbbl"] == 90.3
    # 10000 - 1200
    assert row["remaining_kbbl"] == 8800
    # 5 to 31 December
    assert row["days_left_in_window"] == 27
    # 8800 / 27
    assert row["required_pace_kbd"] == 325.9
    # 8800 / 300
    assert row["days_to_finish_at_observed_pace"] == 29.3
    assert row["overlapping_events"] == []
    assert sorted(row["records"]) == sorted([
        "ev_DOE_SPR_2026_101", "ev_PET_WCSSTUS1_W_20261127", "ev_PET_WCSSTUS1_W_20261204",
    ])


def test_before_the_window_opens_nothing_is_expected_or_observed():
    early = [spr("2026-11-20", 410900), spr("2026-11-27", 410000)]
    [row] = spr_delivery_pace(early + [volume()], [sale()])
    assert row["phase"] == "not_started"
    assert row["expected_pace_kbd"] == 322.6
    assert row["days_elapsed"] == 0
    assert row["expected_delivered_kbbl"] == 0
    for key in ("baseline_week", "spr_draw_kbbl", "observed_pace_kbd", "shortfall_kbbl",
                "required_pace_kbd", "days_to_finish_at_observed_pace"):
        assert row[key] is None
    assert row["remaining_kbbl"] == 10000
    assert row["days_left_in_window"] == 31


def test_after_the_window_closes_the_whole_volume_was_due():
    window = "2026-11-21 to 2026-11-30"
    records = [spr("2026-11-20", 410900), spr("2026-12-04", 401500), volume(kbbl=10000)]
    [row] = spr_delivery_pace(records, [sale(window=window)])
    assert row["phase"] == "window_ended"
    assert row["window_days"] == 10
    assert row["days_elapsed"] == 10
    assert row["expected_delivered_kbbl"] == 10000
    assert row["baseline_week"] == "2026-11-20"
    assert row["spr_draw_kbbl"] == 9400
    assert row["shortfall_kbbl"] == 600
    assert row["remaining_kbbl"] == 600
    assert row["days_left_in_window"] == 0
    # no days left, so no pace can finish it inside the window
    assert row["required_pace_kbd"] is None
    # 600 / (9400 / 10)
    assert row["days_to_finish_at_observed_pace"] == 0.6


def test_without_a_week_before_the_window_the_draw_is_unknown():
    records = [spr("2026-12-04", 408800), volume()]
    [row] = spr_delivery_pace(records, [sale()])
    assert row["phase"] == "in_window"
    assert row["expected_delivered_kbbl"] == 1290.3
    assert row["baseline_week"] is None
    assert row["spr_draw_kbbl"] is None
    assert row["shortfall_kbbl"] is None
    assert row["remaining_kbbl"] is None
    assert row["required_pace_kbd"] is None
    assert row["records"] == ["ev_DOE_SPR_2026_101"]


def test_stocks_that_rose_give_no_finish_time():
    records = [spr("2026-11-27", 410000), spr("2026-12-04", 410300), volume()]
    [row] = spr_delivery_pace(records, [sale()])
    assert row["spr_draw_kbbl"] == -300
    assert row["observed_pace_kbd"] == -75.0
    assert row["remaining_kbbl"] == 10300
    assert row["days_to_finish_at_observed_pace"] is None


def test_the_latest_award_published_is_the_volume():
    first = volume("ev_DOE_SPR_2026_101_award_20261115", 8000, "2026-11-15T20:00:00Z", "DOE.SPR.EXCHANGE.AWARDED")
    later = volume("ev_DOE_SPR_2026_101_award_20261120", 9000, "2026-11-20T20:00:00Z", "DOE.SPR.EXCHANGE.AWARDED")
    posting = dict(volume("ev_DOE_SPR_2026_101_posting", 0), observation_type="document",
                   value="SPR exchange", unit="posting")
    event = sale(sources=[posting["record_id"], first["record_id"], later["record_id"]])
    [row] = spr_delivery_pace(stocks() + [posting, first, later], [event])
    assert row["volume_kbbl"] == 9000
    assert later["record_id"] in row["records"]
    assert first["record_id"] not in row["records"]


def test_the_latest_published_spr_level_wins():
    revised = spr("2026-12-04", 408500, published_at="2026-12-10T15:30:00Z")
    [row] = spr_delivery_pace(stocks() + [revised, volume()], [sale()])
    assert row["spr_draw_kbbl"] == 1500


@pytest.mark.parametrize("status", ["proposed", "revoked"])
def test_proposed_and_revoked_releases_are_left_out(status):
    assert spr_delivery_pace(stocks() + [volume()], [sale(status=status)]) == []


def test_unknown_window_or_volume_is_left_out():
    assert spr_delivery_pace(stocks() + [volume()], [sale(window="unknown")]) == []
    assert spr_delivery_pace(stocks(), [sale()]) == []


def test_without_spr_stocks_there_is_nothing_to_compare():
    assert spr_delivery_pace([volume()], [sale()]) == []


def test_other_instruments_are_ignored():
    other = dict(sale(), instrument="sanction")
    assert spr_delivery_pace(stocks() + [volume()], [other]) == []


def test_releases_with_overlapping_windows_name_each_other():
    second_volume = volume("ev_DOE_SPR_2026_102", 5000)
    second = sale("evt_2026_102", window="2026-12-15 to 2027-01-15", sources=["ev_DOE_SPR_2026_102"])
    third_volume = volume("ev_DOE_SPR_2026_103", 5000)
    third = sale("evt_2027_103", window="2027-02-01 to 2027-02-28", sources=["ev_DOE_SPR_2026_103"])
    rows = spr_delivery_pace(stocks() + [volume(), second_volume, third_volume], [sale(), second, third])
    by_id = {row["event_id"]: row for row in rows}
    assert by_id["evt_2026_101"]["overlapping_events"] == ["evt_2026_102"]
    assert by_id["evt_2026_102"]["overlapping_events"] == ["evt_2026_101"]
    assert by_id["evt_2027_103"]["overlapping_events"] == []


def test_an_spr_level_in_another_unit_is_refused():
    wrong = dict(spr("2026-12-04", 408.8), unit="million barrels")
    with pytest.raises(ValueError):
        spr_delivery_pace([spr("2026-11-27", 410000), wrong, volume()], [sale()])


# spr_scheduled_week: barrels due out of the reserve in the next EIA week.

from core.calcs import spr_scheduled_week  # noqa: E402


def test_the_next_eia_week_gets_seven_days_of_an_even_schedule():
    week = spr_scheduled_week(spr_delivery_pace(stocks() + [volume()], [sale()]))
    assert week["week_ending"] == "2026-12-11"
    assert week["based_on_spr_week"] == "2026-12-04"
    [one] = week["by_event"]
    assert one["event_id"] == "evt_2026_101"
    # 5 to 11 December
    assert one["days_in_week"] == 7
    # 10000 * 7 / 31
    assert one["scheduled_kbbl"] == 2258.1
    # at the pace needed to finish on time: 8800 / 27 * 7
    assert one["catch_up_kbbl"] == 2281.5
    assert week["scheduled_kbbl"] == 2258.1
    assert week["catch_up_kbbl"] == 2281.5
    assert sorted(week["records"]) == sorted([
        "ev_DOE_SPR_2026_101", "ev_PET_WCSSTUS1_W_20261127", "ev_PET_WCSSTUS1_W_20261204",
    ])


def test_releases_are_added_and_a_window_ending_mid_week_counts_its_own_days():
    short_volume = volume("ev_DOE_SPR_2026_102", 1000)
    short = sale("evt_2026_102", window="2026-11-29 to 2026-12-08", sources=["ev_DOE_SPR_2026_102"])
    later_volume = volume("ev_DOE_SPR_2026_103", 5000)
    later = sale("evt_2026_103", window="2026-12-15 to 2027-01-15", sources=["ev_DOE_SPR_2026_103"])
    rows = spr_delivery_pace(stocks() + [volume(), short_volume, later_volume], [sale(), short, later])
    week = spr_scheduled_week(rows)
    by_id = {row["event_id"]: row for row in week["by_event"]}
    # the release that starts after the week is not due yet
    assert set(by_id) == {"evt_2026_101", "evt_2026_102"}
    # 5 to 8 December of a 10-day window
    assert by_id["evt_2026_102"]["days_in_week"] == 4
    assert by_id["evt_2026_102"]["scheduled_kbbl"] == 400
    # 2258.06 + 400
    assert week["scheduled_kbbl"] == 2658.1
    # the reserve's draw is shared by both, so no catch-up figure for either
    assert by_id["evt_2026_101"]["catch_up_kbbl"] is None
    assert by_id["evt_2026_102"]["catch_up_kbbl"] is None
    assert week["catch_up_kbbl"] is None


def test_catch_up_total_is_none_when_any_release_lacks_it():
    records = [spr("2026-12-04", 408800), volume()]
    week = spr_scheduled_week(spr_delivery_pace(records, [sale()]))
    assert week["scheduled_kbbl"] == 2258.1
    assert week["by_event"][0]["catch_up_kbbl"] is None
    assert week["catch_up_kbbl"] is None


def test_no_release_due_in_the_week_gives_none():
    ended = sale(window="2026-11-21 to 2026-11-30")
    assert spr_scheduled_week(spr_delivery_pace(stocks() + [volume()], [ended])) is None
    assert spr_scheduled_week([]) is None


# Overlapping releases share one reserve draw, so they are compared together.

from core.calcs import spr_combined_pace  # noqa: E402


def overlapping():
    short_volume = volume("ev_DOE_SPR_2026_102", 1000)
    short = sale("evt_2026_102", window="2026-11-29 to 2026-12-08", sources=["ev_DOE_SPR_2026_102"])
    later_volume = volume("ev_DOE_SPR_2026_103", 5000)
    later = sale("evt_2026_103", window="2026-12-15 to 2027-01-15", sources=["ev_DOE_SPR_2026_103"])
    return stocks() + [volume(), short_volume, later_volume], [sale(), short, later]


def test_an_overlapping_release_gets_no_shortfall_of_its_own():
    records, events = overlapping()
    by_id = {row["event_id"]: row for row in spr_delivery_pace(records, events)}
    row = by_id["evt_2026_101"]
    # its own schedule is still there
    assert row["expected_delivered_kbbl"] == 1290.3
    # the whole reserve's draw, shared with evt_2026_102
    assert row["spr_draw_kbbl"] == 1200
    for key in ("observed_pace_kbd", "shortfall_kbbl", "remaining_kbbl",
                "required_pace_kbd", "days_to_finish_at_observed_pace"):
        assert row[key] is None, key


def test_overlapping_releases_are_compared_with_the_draw_together():
    records, events = overlapping()
    combined = spr_combined_pace(records, events)
    # the release that has not started is not counted
    assert combined["event_ids"] == ["evt_2026_101", "evt_2026_102"]
    # the last week before the earliest window opens (29 November)
    assert combined["baseline_week"] == "2026-11-27"
    assert combined["latest_spr_week"] == "2026-12-04"
    # 10000 / 31 * 4 days (1 to 4 Dec) plus 1000 / 10 * 6 days (29 Nov to 4 Dec)
    assert combined["expected_delivered_kbbl"] == 1890.3
    assert combined["spr_draw_kbbl"] == 1200
    # 1890.3 - 1200: positive means behind the schedules
    assert combined["shortfall_kbbl"] == 690.3
    # 10000 + 1000 - 1200
    assert combined["remaining_kbbl"] == 9800
    assert sorted(combined["records"]) == sorted([
        "ev_DOE_SPR_2026_101", "ev_DOE_SPR_2026_102",
        "ev_PET_WCSSTUS1_W_20261127", "ev_PET_WCSSTUS1_W_20261204",
    ])


def test_a_single_release_needs_no_combined_figure():
    assert spr_combined_pace(stocks() + [volume()], [sale()]) is None


def test_no_combined_figure_without_a_week_before_the_windows():
    records, events = overlapping()
    later_only = [r for r in records if r.get("series_id") != "PET.WCSSTUS1.W"] + [spr("2026-12-04", 408800)]
    assert spr_combined_pace(later_only, events) is None


def test_a_release_not_yet_started_still_owes_its_whole_volume_when_it_overlaps():
    records, events = overlapping()
    by_id = {row["event_id"]: row for row in spr_delivery_pace(records, events)}
    assert by_id["evt_2026_103"]["phase"] == "not_started"
    assert by_id["evt_2026_103"]["remaining_kbbl"] == 5000


def test_the_weekly_run_lists_the_combined_figure():
    from run.weekly import _calculations

    records, events = overlapping()
    [calc] = [c for c in _calculations(records, events) if c["code_ref"] == "core.calcs.spr_combined_pace"]
    assert calc["name"] == "spr_combined_pace_2026-12-04"
    assert calc["result"]["shortfall_kbbl"] == 690.3
    assert len(calc["records"]) == 4


# Release terms travel with the pace, so the agents can tell a sale from an exchange.


def test_the_pace_carries_the_release_terms():
    terms = {"release_type": "exchange", "authority": "unknown",
             "earliest_return_month": "2027-04", "latest_return_month": "2029-12"}
    [row] = spr_delivery_pace(stocks() + [volume()], [dict(sale(), spr_terms=terms)])
    assert row["release_type"] == "exchange"
    assert row["authority"] == "unknown"
    assert row["earliest_return_month"] == "2027-04"
    assert row["latest_return_month"] == "2029-12"


def test_without_terms_the_type_comes_from_the_volume_series():
    award = volume(series_id="DOE.SPR.EXCHANGE.AWARDED")
    [row] = spr_delivery_pace(stocks() + [award], [sale()])
    assert row["release_type"] == "exchange"
    assert row["authority"] == "unknown"
    assert row["earliest_return_month"] is None
    [row] = spr_delivery_pace(stocks() + [volume()], [sale()])
    assert row["release_type"] == "sale"


def test_each_row_carries_the_grades_and_sites_offered():
    terms = {"release_type": "exchange", "authority": "unknown", "earliest_return_month": None,
             "latest_return_month": None, "grades": ["sour"], "sites": ["Big Hill", "Bryan Mound"]}
    [row] = spr_delivery_pace(stocks() + [volume()], [{**sale(), "spr_terms": terms}])
    assert row["grades"] == ["sour"]
    assert row["sites"] == ["Big Hill", "Bryan Mound"]


def test_without_grades_and_sites_they_are_unknown():
    [row] = spr_delivery_pace(stocks() + [volume()], [sale()])
    assert row["grades"] is None and row["sites"] is None


# Week-on-week change in the combined shortfall (item E1): a shortfall that
# narrows is catch-up; one that keeps widening is a lasting delay.

from core.calcs import spr_shortfall_change  # noqa: E402


def a_week_later(spr_level):
    """The overlapping releases one EIA week on, with the reserve at spr_level."""
    records, events = overlapping()
    return records + [spr("2026-12-11", spr_level)], events


def test_a_shortfall_that_widens_means_the_reserve_drew_less_than_scheduled():
    records, events = a_week_later(407000)
    change = spr_shortfall_change(records, events)
    assert change["latest_spr_week"] == "2026-12-11"
    assert change["prior_spr_week"] == "2026-12-04"
    assert change["event_ids"] == ["evt_2026_101", "evt_2026_102"]
    # 10000 / 31 * 11 days plus the whole 1000, minus the 3000 drawn since 27 Nov
    assert change["shortfall_kbbl"] == 1548.4
    assert change["prior_shortfall_kbbl"] == 690.3
    # due in the week: 10000 / 31 * 7 days plus 1000 / 10 * 4 days (5 to 8 Dec)
    assert change["scheduled_in_week_kbbl"] == 2658.1
    assert change["drawn_in_week_kbbl"] == 1800  # 408800 - 407000
    assert change["change_kbbl"] == 858.1  # 2658.1 - 1800, unrounded first
    assert change["week_vs_schedule"] == "slower"
    assert sorted(change["records"]) == sorted([
        "ev_DOE_SPR_2026_101", "ev_DOE_SPR_2026_102", "ev_PET_WCSSTUS1_W_20261127",
        "ev_PET_WCSSTUS1_W_20261204", "ev_PET_WCSSTUS1_W_20261211",
    ])


def test_a_shortfall_that_narrows_means_catch_up():
    records, events = a_week_later(404000)
    change = spr_shortfall_change(records, events)
    assert change["drawn_in_week_kbbl"] == 4800
    assert change["change_kbbl"] == -2141.9
    assert change["week_vs_schedule"] == "faster"


def test_no_change_when_the_week_before_had_other_releases_under_way():
    # On 27 Nov neither window had opened, so there is nothing to compare with.
    records, events = overlapping()
    assert spr_shortfall_change(records, events) is None


def test_no_change_without_the_week_just_before():
    records, events = a_week_later(407000)
    gap = [r for r in records if r.get("record_id") != "ev_PET_WCSSTUS1_W_20261204"]
    assert spr_shortfall_change(gap, events) is None


def test_the_combined_figure_can_be_read_at_an_earlier_week():
    records, events = a_week_later(407000)
    earlier = spr_combined_pace(records, events, week="2026-12-04")
    assert earlier["latest_spr_week"] == "2026-12-04"
    assert earlier["shortfall_kbbl"] == 690.3


def test_the_weekly_run_lists_the_shortfall_change():
    from run.weekly import _calculations

    records, events = a_week_later(407000)
    [calc] = [c for c in _calculations(records, events) if c["code_ref"] == "core.calcs.spr_shortfall_change"]
    assert calc["name"] == "spr_shortfall_change_2026-12-11"
    assert calc["result"]["week_vs_schedule"] == "slower"


# Ask Ray, 2026-12-10 (ray_8be3c33595): judge persistence in weeks, but judge a
# lasting delay against the delivery deadline and the pace needed to catch up.


def test_the_combined_figure_gives_the_pace_needed_to_finish_by_the_last_window():
    records, events = overlapping()
    combined = spr_combined_pace(records, events)
    assert combined["last_delivery_end"] == "2026-12-31"
    assert combined["days_left_to_last_end"] == 27  # 5 to 31 December
    # 9800 left / 27 days; earlier windows can need more
    assert combined["required_pace_kbd"] == 363


def test_no_required_pace_once_the_last_window_has_closed():
    records, events = overlapping()
    later = records + [spr("2027-01-01", 399000)]
    combined = spr_combined_pace(later, [e for e in events if e["event_id"] != "evt_2026_103"])
    assert combined["days_left_to_last_end"] == 0
    assert combined["required_pace_kbd"] is None


def test_the_change_gives_the_week_draw_as_a_daily_pace():
    records, events = a_week_later(407000)
    change = spr_shortfall_change(records, events)
    assert change["drawn_pace_kbd"] == 257.1  # 1800 / 7
    assert change["required_pace_kbd"] == 400  # 8000 left / 20 days (12 to 31 Dec)
    # the week before cannot be compared, so the count stops at this week
    assert change["weeks_widening"] == 1


def two_weeks_later(level_11, level_18):
    records, events = overlapping()
    events = [e for e in events if e["event_id"] != "evt_2026_103"]
    return records + [spr("2026-12-11", level_11), spr("2026-12-18", level_18)], events


def test_weeks_widening_counts_back_while_the_shortfall_grew():
    change = spr_shortfall_change(*two_weeks_later(407000, 406000))
    # due 10000 / 31 * 7 in the week to 18 Dec, drawn only 1000
    assert change["week_vs_schedule"] == "slower"
    assert change["weeks_widening"] == 2


def test_weeks_widening_is_zero_when_the_latest_week_caught_up():
    change = spr_shortfall_change(*two_weeks_later(407000, 400000))
    assert change["week_vs_schedule"] == "faster"
    assert change["weeks_widening"] == 0


# Ask Ray, 2026-12-10 (ray_49e9d5c3fa): a shared draw shows combined execution,
# not which release was delivered first. Split it only as labelled scenarios,
# and treat barrels still owed after a window closed as unresolved.

from core.calcs import spr_allocation_scenarios  # noqa: E402


def by_event(rows):
    return {row["event_id"]: row for row in rows}


def test_earliest_deadline_first_fills_the_earlier_release_before_the_later():
    records, events = overlapping()
    result = spr_allocation_scenarios(records, events)
    assert result["latest_spr_week"] == "2026-12-04"
    assert result["spr_draw_kbbl"] == 1200
    rows = by_event(result["earliest_deadline_first"])
    # evt_2026_102 ends 8 Dec, so it takes the first 1000 of the 1200 drawn
    assert rows["evt_2026_102"]["assigned_draw_kbbl"] == 1000
    assert rows["evt_2026_102"]["remaining_kbbl"] == 0
    assert rows["evt_2026_101"]["assigned_draw_kbbl"] == 200
    assert rows["evt_2026_101"]["remaining_kbbl"] == 9800
    assert rows["evt_2026_101"]["days_left_in_window"] == 27
    assert rows["evt_2026_101"]["required_pace_kbd"] == 363  # 9800 / 27
    assert rows["evt_2026_101"]["owed_after_window_kbbl"] is None  # window still open


def test_in_proportion_splits_the_draw_by_what_each_schedule_had_due():
    records, events = overlapping()
    rows = by_event(spr_allocation_scenarios(records, events)["in_proportion"])
    # due so far: 10000 / 31 * 4 and 1000 / 10 * 6; 1200 split in that ratio
    assert rows["evt_2026_101"]["assigned_draw_kbbl"] == 819.1
    assert rows["evt_2026_102"]["assigned_draw_kbbl"] == 380.9
    assert rows["evt_2026_101"]["required_pace_kbd"] == 340
    assert rows["evt_2026_102"]["required_pace_kbd"] == 154.8  # 619.1 / 4 days


def test_barrels_owed_after_a_window_closed_are_shown_not_moved_or_dropped():
    records, events = a_week_later(407000)
    rows = by_event(spr_allocation_scenarios(records, events)["in_proportion"])
    late = rows["evt_2026_102"]  # window ended 8 Dec, before the 11 Dec week
    assert late["window_ended"] is True
    assert late["days_left_in_window"] == 0
    assert late["required_pace_kbd"] is None
    assert late["owed_after_window_kbbl"] == 340.4
    early = by_event(spr_allocation_scenarios(records, events)["earliest_deadline_first"])
    assert early["evt_2026_102"]["owed_after_window_kbbl"] == 0
    assert early["evt_2026_101"]["required_pace_kbd"] == 400  # 8000 / 20 days


def test_no_scenarios_without_a_combined_figure():
    assert spr_allocation_scenarios(stocks() + [volume()], [sale()]) is None


def test_the_weekly_run_lists_the_scenarios():
    from run.weekly import _calculations

    records, events = overlapping()
    [calc] = [c for c in _calculations(records, events) if c["code_ref"] == "core.calcs.spr_allocation_scenarios"]
    assert calc["name"] == "spr_allocation_scenarios_2026-12-04"


# Ask Ray, 2026-12-10 (ray_2918db9d9b): map delivery dates to the actual
# contract months; the futures front month is not necessarily the period that
# holds the missed physical deliveries.

from core.calcs import spr_delivery_months  # noqa: E402


def curve_day(day="2026-12-09", months=("2027-01", "2027-02")):
    return {
        "date": day,
        "curve": [{"position": f"M{i}", "contract": m, "usd_bbl": 80.0} for i, m in enumerate(months, 1)],
        "records": [f"ev_NYMEX_CL_{m.replace('-', '_')}_{day.replace('-', '')}" for m in months],
    }


def test_barrels_still_scheduled_are_placed_in_their_delivery_months():
    records, events = overlapping()
    result = spr_delivery_months(spr_delivery_pace(records, events), [curve_day()])
    assert result["based_on_spr_week"] == "2026-12-04"
    assert result["curve_date"] == "2026-12-09"
    dec, jan = result["months"]
    assert dec["month"] == "2026-12"
    # from 5 Dec: 10000 / 31 * 27 days + 1000 / 10 * 4 days + 5000 / 32 * 17 days
    assert dec["scheduled_kbbl"] == 11765.9
    # its contract expired before the curve date: no futures month holds it
    assert dec["curve_position"] == "expired"
    assert jan["month"] == "2027-01"
    assert jan["scheduled_kbbl"] == 2343.8  # 5000 / 32 * 15 days
    assert jan["curve_position"] == "M1"
    assert [e["event_id"] for e in jan["by_event"]] == ["evt_2026_103"]
    assert "ev_NYMEX_CL_2027_01_20261209" in result["records"]


def test_a_month_past_the_curve_has_no_position():
    records, events = overlapping()
    result = spr_delivery_months(spr_delivery_pace(records, events), [curve_day(months=("2026-12",))])
    dec, jan = result["months"]
    assert dec["curve_position"] == "M1"
    assert jan["curve_position"] is None


def test_without_a_curve_the_months_are_still_given():
    records, events = overlapping()
    result = spr_delivery_months(spr_delivery_pace(records, events), [])
    assert result["curve_date"] is None
    assert [m["curve_position"] for m in result["months"]] == [None, None]


def test_nothing_left_to_schedule_gives_none():
    records = stocks() + [volume(), spr("2027-01-08", 398000)]
    assert spr_delivery_months(spr_delivery_pace(records, [sale()]), []) is None


def test_the_weekly_run_lists_the_delivery_months():
    from run.weekly import _calculations

    records, events = overlapping()
    [calc] = [c for c in _calculations(records, events) if c["code_ref"] == "core.calcs.spr_delivery_months"]
    assert calc["name"] == "spr_delivery_months_2026-12-04"
    assert [m["month"] for m in calc["result"]["months"]] == ["2026-12", "2027-01"]
