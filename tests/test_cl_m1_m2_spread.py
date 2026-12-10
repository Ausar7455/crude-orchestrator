"""Tests for core.calcs.daily_cl_m1_m2_spread. Written before the code.

M1 is the earliest contract month that settled that day; M2 the next. An
expired contract has no more settlements, so the roll needs no calendar.
"""
import pytest

from core.calcs import daily_cl_m1_m2_spread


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


def test_m1_minus_m2_per_day_with_the_change():
    days = daily_cl_m1_m2_spread([
        settle("2027-01", "2026-12-08", 82.29), settle("2027-02", "2026-12-08", 81.52),
        settle("2027-01", "2026-12-09", 82.01), settle("2027-02", "2026-12-09", 81.18),
        settle("2027-03", "2026-12-09", 80.55),
    ])
    assert [d["date"] for d in days] == ["2026-12-08", "2026-12-09"]
    last = days[-1]
    assert last["m1_contract"] == "2027-01" and last["m2_contract"] == "2027-02"
    assert last["m1_usd_bbl"] == 82.01 and last["m2_usd_bbl"] == 81.18
    assert last["m1_minus_m2_usd_bbl"] == 0.83
    assert last["change_from_prior_usd_bbl"] == 0.06
    assert last["records"] == ["ev_NYMEX_CL_2027_01_20261209", "ev_NYMEX_CL_2027_02_20261209"]
    assert days[0]["change_from_prior_usd_bbl"] is None


def test_after_expiry_the_next_two_contracts_are_m1_and_m2():
    [day] = daily_cl_m1_m2_spread([settle("2027-02", "2026-12-22", 81.0), settle("2027-03", "2026-12-22", 80.4)])
    assert (day["m1_contract"], day["m2_contract"]) == ("2027-02", "2027-03")
    assert day["m1_minus_m2_usd_bbl"] == 0.6


def test_a_change_across_a_roll_is_not_reported():
    """M1 on the 19th and on the 22nd are different contracts; their spreads do not compare."""
    days = daily_cl_m1_m2_spread([
        settle("2027-01", "2026-12-19", 82.0), settle("2027-02", "2026-12-19", 81.2),
        settle("2027-02", "2026-12-22", 81.0), settle("2027-03", "2026-12-22", 80.4),
    ])
    assert days[-1]["change_from_prior_usd_bbl"] is None
    assert days[-1]["rolled"] is True and days[0]["rolled"] is False


def test_a_day_with_one_contract_is_left_out():
    assert daily_cl_m1_m2_spread([settle("2027-01", "2026-12-09", 82.01)]) == []


def test_other_series_are_ignored_and_a_wrong_unit_is_refused():
    other = dict(settle("2027-01", "2026-12-09", 82.01), series_id="PET.RWTC.D", contract=None)
    assert daily_cl_m1_m2_spread([other]) == []
    with pytest.raises(ValueError):
        daily_cl_m1_m2_spread([dict(settle("2027-01", "2026-12-09", 82.01), unit="USD/gal")])


def test_the_latest_publication_wins():
    days = daily_cl_m1_m2_spread([
        settle("2027-01", "2026-12-09", 82.00, "2026-12-09T23:00:00Z"),
        settle("2027-01", "2026-12-09", 82.01, "2026-12-10T23:00:00Z"),
        settle("2027-02", "2026-12-09", 81.18),
    ])
    assert days[0]["m1_usd_bbl"] == 82.01
