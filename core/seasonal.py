"""Seasonal window statistics computed from per-contract daily history.

Seasonality is a base rate, not a cause. These functions measure how often a
calendar window rose in the past, test that honestly (walk-forward, only years
known at the time), and show how likely the pattern is to be luck.
"""
from __future__ import annotations

import math
from statistics import mean, median

MONTH_CODES = "fghjkmnquvxz"  # Jan..Dec futures month letters


def _closes(rows, month_code, contract_year):
    suffix = f"{contract_year % 100:02d}"
    code = f"cl{month_code}{suffix}"
    out = {}
    for r in rows:
        if r["contract_code"] == code and str(r["contract_year"]) == str(contract_year) and r["close"] not in ("", None):
            out[r["date"]] = float(r["close"])
    return out


def window_returns(rows, month_code, entry_mmdd, exit_mmdd, first_year, last_year, contract_year_offset=0):
    """Percent change of one contract month between two calendar dates, per year.

    Entry uses the first trading day on or after entry_mmdd; exit uses the last
    trading day on or before exit_mmdd. If exit_mmdd is earlier in the calendar
    than entry_mmdd the window crosses New Year. Years with missing data are skipped.
    """
    if month_code not in MONTH_CODES:
        raise ValueError(f"unknown month code {month_code!r}")
    crosses_year = exit_mmdd < entry_mmdd
    results = []
    for year in range(first_year, last_year + 1):
        closes = _closes(rows, month_code, year + contract_year_offset)
        if not closes:
            continue
        entry_key = f"{year}-{entry_mmdd}"
        exit_key = f"{year + 1 if crosses_year else year}-{exit_mmdd}"
        dates = sorted(closes)
        entries = [d for d in dates if d >= entry_key]
        exits = [d for d in dates if d <= exit_key]
        if not entries or not exits or exits[-1] <= entries[0]:
            continue
        e, x = entries[0], exits[-1]
        results.append({"year": year, "entry_date": e, "exit_date": x,
                        "entry": closes[e], "exit": closes[x],
                        "pct": (closes[x] / closes[e] - 1) * 100})
    return results


def summarize(results):
    pcts = [r["pct"] for r in results]
    if not pcts:
        return {"n": 0}
    return {"n": len(pcts), "win_rate": sum(p > 0 for p in pcts) / len(pcts),
            "mean_pct": mean(pcts), "median_pct": median(pcts),
            "best_pct": max(pcts), "worst_pct": min(pcts)}


def walk_forward(results, min_history=10):
    """For each year, estimate P(up) from earlier years only, then score it.

    p_up is Laplace-smoothed: (ups + 0.5) / (n + 1). Returns one row per tested
    year with the forecast, the outcome (1 if up) and its Brier score.
    """
    ordered = sorted(results, key=lambda r: r["year"])
    out = []
    for i, r in enumerate(ordered):
        past = ordered[:i]
        if len(past) < min_history:
            continue
        ups = sum(p["pct"] > 0 for p in past)
        p_up = (ups + 0.5) / (len(past) + 1)
        outcome = 1 if r["pct"] > 0 else 0
        out.append({"year": r["year"], "p_up": p_up, "outcome": outcome, "brier": (p_up - outcome) ** 2})
    return out


def binomial_tail(n, k, p=0.5):
    """Probability of k or more successes in n coin flips with success chance p."""
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))
