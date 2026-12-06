"""Tier-1 deterministic calculations.

These are the rulebook and the scoreboard: the agents may explain these numbers,
but only this code computes them. Change only with a passing test.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Sequence

GALLONS_PER_BARREL = 42


def calendar_spread(m1: float, m2: float) -> float:
    """Near minus next contract (USD/bbl). Positive = backwardation."""
    return m1 - m2


def spread(a: float, b: float) -> float:
    """Generic price difference a - b, e.g. Brent - WTI (USD/bbl)."""
    return a - b


def crack_321(rbob_usd_gal: float, ho_usd_gal: float, cl_usd_bbl: float) -> float:
    """3-2-1 crack spread in USD per barrel of crude.

    (2 x gasoline + 1 x heating oil - 3 x crude) / 3, with RBOB and HO converted
    from USD/gallon to USD/barrel. Approximates refining margin, not refinery profit.
    """
    gasoline = 2 * rbob_usd_gal * GALLONS_PER_BARREL
    heating_oil = ho_usd_gal * GALLONS_PER_BARREL
    return (gasoline + heating_oil - 3 * cl_usd_bbl) / 3


def balance_residual(
    production: float,
    imports: float,
    exports: float,
    refinery_inputs: float,
    other: float,
    stock_change: float,
) -> float:
    """How far the oil balance identity is from closing (same units, same period).

    production + imports - exports - refinery_inputs - other should equal stock_change.
    Returns (implied stock change) - (reported stock change). Zero means it closes;
    a large value means the data, not the market, may be moving.
    """
    implied = production + imports - exports - refinery_inputs - other
    return implied - stock_change


def brier_score(probabilities: Sequence[float], outcomes: Sequence[int]) -> float:
    """Mean squared error of probability forecasts. 0 = perfect, 0.25 = coin flip."""
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("probabilities and outcomes must be non-empty and the same length")
    total = 0.0
    for p, o in zip(probabilities, outcomes):
        if not 0.0 <= p <= 1.0:
            raise ValueError(f"probability out of range: {p}")
        if o not in (0, 1):
            raise ValueError(f"outcome must be 0 or 1: {o}")
        total += (p - o) ** 2
    return total / len(probabilities)


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def point_in_time(records: Iterable[dict], cutoff: datetime) -> list[dict]:
    """Keep only records published at or before the cutoff.

    Uses published_at (when the value became public), never the observation period.
    """
    if cutoff.tzinfo is None:
        raise ValueError("cutoff must be timezone-aware")
    return [r for r in records if _parse(r["published_at"]) <= cutoff]
