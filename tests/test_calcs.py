"""Tests for the tier-1 deterministic calculations. Written before the code (TDD)."""
from datetime import datetime, timezone

import pytest

from core.calcs import (
    balance_residual,
    brier_score,
    calendar_spread,
    crack_321,
    point_in_time,
    spread,
)


def test_calendar_spread_positive_means_backwardation():
    # M1 above M2 = backwardation (near barrels scarcer)
    assert calendar_spread(m1=72.50, m2=72.10) == pytest.approx(0.40)
    assert calendar_spread(m1=70.00, m2=70.30) == pytest.approx(-0.30)


def test_brent_wti_spread():
    assert spread(76.00, 72.25) == pytest.approx(3.75)


def test_crack_321_converts_gallons_to_barrels():
    # RBOB 2.10 $/gal, HO 2.40 $/gal, CL 70 $/bbl
    # (2*2.10*42 + 2.40*42 - 3*70) / 3 = (176.4 + 100.8 - 210) / 3 = 22.4
    assert crack_321(rbob_usd_gal=2.10, ho_usd_gal=2.40, cl_usd_bbl=70.0) == pytest.approx(22.4)


def test_balance_residual_zero_when_identity_closes():
    # production + imports - exports - refinery_inputs - other = stock change
    r = balance_residual(
        production=13_300, imports=6_500, exports=4_000,
        refinery_inputs=15_900, other=0, stock_change=-100,
    )
    assert r == pytest.approx(0.0)


def test_balance_residual_reports_unexplained_barrels():
    r = balance_residual(
        production=13_300, imports=6_500, exports=4_000,
        refinery_inputs=15_900, other=0, stock_change=200,
    )
    assert r == pytest.approx(-300.0)


def test_brier_score_perfect_and_coin_flip():
    assert brier_score([1.0, 0.0], [1, 0]) == pytest.approx(0.0)
    assert brier_score([0.5, 0.5], [1, 0]) == pytest.approx(0.25)


def test_brier_score_rejects_bad_inputs():
    with pytest.raises(ValueError):
        brier_score([0.5], [1, 0])
    with pytest.raises(ValueError):
        brier_score([1.2], [1])
    with pytest.raises(ValueError):
        brier_score([0.5], [2])


def test_point_in_time_drops_records_published_after_cutoff():
    cutoff = datetime(2027, 1, 13, 14, 0, tzinfo=timezone.utc)
    records = [
        {"record_id": "ev_a", "published_at": "2027-01-13T15:30:00Z"},  # after cutoff
        {"record_id": "ev_b", "published_at": "2027-01-06T15:30:00Z"},
        {"record_id": "ev_c", "published_at": "2027-01-13T14:00:00Z"},  # exactly at cutoff: allowed
    ]
    kept = [r["record_id"] for r in point_in_time(records, cutoff)]
    assert kept == ["ev_b", "ev_c"]


def test_point_in_time_requires_timezone_aware_cutoff():
    with pytest.raises(ValueError):
        point_in_time([], datetime(2027, 1, 13))
