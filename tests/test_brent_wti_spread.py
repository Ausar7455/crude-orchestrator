"""Tests for core.calcs.daily_brent_wti_spread. Written before the code.

Prices are EIA daily spot first releases (USD/bbl) from early December 2026.
"""
import pytest

from core.calcs import daily_brent_wti_spread

SERIES = {"brent": ("PET.RBRTE.D", "RBRTE"), "wti": ("PET.RWTC.D", "RWTC")}


def price(kind, day, value, published_at="2026-12-09T09:00:00Z", vintage="first_release"):
    series_id, short = SERIES[kind]
    return {
        "record_id": f"ev_PET_{short}_D_{day.replace('-', '')}_{vintage}",
        "source": "EIA",
        "series_id": series_id,
        "value": value,
        "unit": "USD/bbl",
        "observation_period": {"start": day, "end": day},
        "published_at": published_at,
        "vintage": vintage,
    }


def three_days():
    return [
        price("brent", "2026-12-04", 96.89), price("wti", "2026-12-04", 85.15),
        price("brent", "2026-12-07", 95.19), price("wti", "2026-12-07", 83.58),
        price("brent", "2026-12-08", 101.36), price("wti", "2026-12-08", 84.21),
    ]


def test_spread_is_brent_minus_wti_in_cents():
    days = daily_brent_wti_spread(three_days())
    assert [d["date"] for d in days] == ["2026-12-04", "2026-12-07", "2026-12-08"]
    last = days[-1]
    assert last["brent_usd_bbl"] == 101.36
    assert last["wti_usd_bbl"] == 84.21
    # 101.36 - 84.21, rounded to the cent (no 17.149999...)
    assert last["spread_usd_bbl"] == 17.15
    assert last["records"] == ["ev_PET_RBRTE_D_20261208_first_release", "ev_PET_RWTC_D_20261208_first_release"]


def test_change_is_against_the_previous_day_with_both_prices():
    days = daily_brent_wti_spread(three_days())
    assert days[0]["change_from_prior_usd_bbl"] is None
    # 11.61 - 11.74
    assert days[1]["change_from_prior_usd_bbl"] == -0.13
    # 17.15 - 11.61
    assert days[2]["change_from_prior_usd_bbl"] == 5.54


def test_a_day_with_only_one_price_is_skipped():
    # 2026-11-26 was Thanksgiving: EIA has Brent but no WTI.
    records = three_days() + [price("brent", "2026-11-26", 98.14)]
    assert "2026-11-26" not in [d["date"] for d in daily_brent_wti_spread(records)]


def test_the_latest_published_price_wins():
    revised = price("brent", "2026-12-08", 101.06, published_at="2026-12-10T09:00:00Z", vintage="revised")
    last = daily_brent_wti_spread(three_days() + [revised])[-1]
    assert last["spread_usd_bbl"] == 16.85
    assert revised["record_id"] in last["records"]


def test_other_series_are_ignored():
    other = dict(price("wti", "2026-12-08", 1.0), series_id="PET.WCESTUS1.W", unit="thousand barrels")
    assert len(daily_brent_wti_spread(three_days() + [other])) == 3


def test_a_wrong_unit_is_refused():
    bad = dict(price("wti", "2026-12-08", 84.21), unit="USD/gal")
    records = [r for r in three_days() if r["record_id"] != "ev_PET_RWTC_D_20261208_first_release"] + [bad]
    with pytest.raises(ValueError, match="unit"):
        daily_brent_wti_spread(records)
