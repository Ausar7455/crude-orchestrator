"""Tests for core.calcs.daily_cl_curve. Written before the code.

M1 is the earliest contract month that settled that day, M2 the next, up to M6.
An expired contract has no more settlements, so the roll needs no calendar.
The curve stops at the first missing month, so a contract that failed to load
never lets a later one slide into its place.
"""
import pytest

from core.calcs import daily_cl_curve

MONTHS = ["2027-01", "2027-02", "2027-03", "2027-04", "2027-05", "2027-06", "2027-07"]


def settle(month, day, price, published_at=None):
    return {
        "record_id": f"ev_NYMEX_CL_{month.replace('-', '_')}_{day.replace('-', '')}",
        "series_id": f"NYMEX.CL.{month}",
        "value": price,
        "unit": "USD/bbl",
        "observation_period": {"start": day, "end": day},
        "published_at": published_at or f"{day}T23:00:00Z",
        "contract": {"exchange": "NYMEX", "root": "CL", "contract_month": month, "continuous": False},
    }


def full_curve(day, prices, months=MONTHS):
    return [settle(month, day, price) for month, price in zip(months, prices)]


def test_six_months_with_the_two_spreads_and_their_changes():
    days = daily_cl_curve([
        *full_curve("2026-12-08", [82.29, 81.52, 80.90, 80.30, 79.80, 79.30]),
        *full_curve("2026-12-09", [82.01, 81.18, 80.55, 80.00, 79.50, 79.04, 78.60]),
    ])
    assert [d["date"] for d in days] == ["2026-12-08", "2026-12-09"]
    last = days[-1]
    assert [point["position"] for point in last["curve"]] == ["M1", "M2", "M3", "M4", "M5", "M6"]
    assert last["curve"][0] == {"position": "M1", "contract": "2027-01", "usd_bbl": 82.01}
    assert last["curve"][5] == {"position": "M6", "contract": "2027-06", "usd_bbl": 79.04}
    assert last["m1_minus_m2_usd_bbl"] == 0.83
    assert last["m1_minus_m6_usd_bbl"] == 2.97
    assert last["change_from_prior_m1_m2_usd_bbl"] == 0.06
    assert last["change_from_prior_m1_m6_usd_bbl"] == -0.02
    assert len(last["records"]) == 6 and last["records"][0] == "ev_NYMEX_CL_2027_01_20261209"
    assert days[0]["change_from_prior_m1_m2_usd_bbl"] is None


def test_after_expiry_the_curve_starts_at_the_next_contract():
    [day] = daily_cl_curve(full_curve("2026-12-22", [81.0, 80.4, 79.9, 79.4, 78.9, 78.5], MONTHS[1:]))
    assert day["curve"][0]["contract"] == "2027-02" and day["curve"][5]["contract"] == "2027-07"
    assert day["m1_minus_m2_usd_bbl"] == 0.6


def test_a_change_across_a_roll_is_not_reported():
    """M1 on the 19th and on the 22nd are different contracts; their spreads do not compare."""
    days = daily_cl_curve([
        *full_curve("2026-12-19", [82.0, 81.2, 80.6, 80.0, 79.5, 79.0]),
        *full_curve("2026-12-22", [81.0, 80.4, 79.9, 79.4, 78.9, 78.5], MONTHS[1:]),
    ])
    assert days[-1]["rolled"] is True and days[0]["rolled"] is False
    assert days[-1]["change_from_prior_m1_m2_usd_bbl"] is None
    assert days[-1]["change_from_prior_m1_m6_usd_bbl"] is None


def test_a_missing_month_ends_the_curve():
    """Without March, April must not be reported as M3; M1-M6 is then unknown."""
    records = [r for r in full_curve("2026-12-09", [82.01, 81.18, 80.55, 80.00, 79.50, 79.04, 78.60])
               if r["series_id"] != "NYMEX.CL.2027-03"]
    [day] = daily_cl_curve(records)
    assert [point["contract"] for point in day["curve"]] == ["2027-01", "2027-02"]
    assert day["m1_minus_m2_usd_bbl"] == 0.83
    assert day["m1_minus_m6_usd_bbl"] is None


def test_a_missing_m2_leaves_the_day_out():
    records = [settle("2027-01", "2026-12-09", 82.01), settle("2027-03", "2026-12-09", 80.55)]
    assert daily_cl_curve(records) == []


def test_a_day_with_one_contract_is_left_out():
    assert daily_cl_curve([settle("2027-01", "2026-12-09", 82.01)]) == []


def test_the_m1_m6_change_needs_six_months_on_both_days():
    days = daily_cl_curve([
        *full_curve("2026-12-08", [82.29, 81.52]),
        *full_curve("2026-12-09", [82.01, 81.18, 80.55, 80.00, 79.50, 79.04]),
    ])
    assert days[-1]["change_from_prior_m1_m2_usd_bbl"] == 0.06
    assert days[-1]["change_from_prior_m1_m6_usd_bbl"] is None


def test_other_series_are_ignored_and_a_wrong_unit_is_refused():
    other = dict(settle("2027-01", "2026-12-09", 82.01), series_id="PET.RWTC.D", contract=None)
    assert daily_cl_curve([other]) == []
    with pytest.raises(ValueError):
        daily_cl_curve([dict(settle("2027-01", "2026-12-09", 82.01), unit="USD/gal")])


def test_the_latest_publication_wins():
    days = daily_cl_curve([
        settle("2027-01", "2026-12-09", 82.00, "2026-12-09T23:00:00Z"),
        settle("2027-01", "2026-12-09", 82.01, "2026-12-10T23:00:00Z"),
        settle("2027-02", "2026-12-09", 81.18),
    ])
    assert days[0]["curve"][0]["usd_bbl"] == 82.01


def test_m2_minus_m3_checks_whether_a_front_spread_move_is_just_the_front_month():
    # Ask Ray, 2026-12-10: corroborate M1-M2 with the adjacent spread, so an
    # expiry distortion in M1 alone is not read as a change in supply.
    days = daily_cl_curve([
        *full_curve("2026-12-08", [82.29, 81.52, 80.90, 80.30, 79.80, 79.30]),
        *full_curve("2026-12-09", [82.01, 81.18, 80.55, 80.00, 79.50, 79.04]),
    ])
    assert days[0]["m2_minus_m3_usd_bbl"] == 0.62  # 81.52 - 80.90
    assert days[1]["m2_minus_m3_usd_bbl"] == 0.63  # 81.18 - 80.55
    assert days[0]["change_from_prior_m2_m3_usd_bbl"] is None
    assert days[1]["change_from_prior_m2_m3_usd_bbl"] == 0.01


def test_without_m3_there_is_no_m2_m3_spread():
    days = daily_cl_curve([
        *full_curve("2026-12-08", [82.29, 81.52]),
        *full_curve("2026-12-09", [82.01, 81.18, 80.55]),
    ])
    assert days[0]["m2_minus_m3_usd_bbl"] is None
    assert days[1]["m2_minus_m3_usd_bbl"] == 0.63
    assert days[1]["change_from_prior_m2_m3_usd_bbl"] is None


def test_a_m2_m3_change_across_a_roll_is_not_reported():
    days = daily_cl_curve([
        *full_curve("2026-12-19", [82.0, 81.2, 80.6, 80.0, 79.5, 79.0]),
        *full_curve("2026-12-22", [81.0, 80.4, 79.9, 79.4, 78.9, 78.5], MONTHS[1:]),
    ])
    assert days[1]["m2_minus_m3_usd_bbl"] == 0.5
    assert days[1]["change_from_prior_m2_m3_usd_bbl"] is None
