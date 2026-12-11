"""Tier-1 deterministic calculations.

These are the rulebook and the scoreboard: the agents may explain these numbers,
but only this code computes them. Change only with a passing test.
"""
from __future__ import annotations

import math
import statistics
from datetime import date, datetime, timedelta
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


# EIA weekly series used in the US crude balance, and the unit each must carry.
CRUDE_BALANCE_SERIES = {
    "PET.WCESTUS1.W": ("stocks", "thousand barrels"),
    "PET.WCRFPUS2.W": ("production", "thousand b/d"),
    "PET.WCRIMUS2.W": ("imports", "thousand b/d"),
    "PET.WCREXUS2.W": ("exports", "thousand b/d"),
    "PET.WCRRIUS2.W": ("refinery_inputs", "thousand b/d"),
    "PET.WCSSTUS1.W": ("spr_stocks", "thousand barrels"),
}
DAYS_PER_WEEK = 7
# EIA monthly "transfers to crude oil supply" (crude side), thousand b/d. EIA's
# weekly balance has this line too, but its API does not carry it weekly.
CRUDE_TRANSFERS_MONTHLY = "PET.M_EPC0_TVP_NUS_MBBLD.M"
TRANSFERS_UNIT = "thousand b/d"


def weekly_crude_balance(records: Iterable[dict]) -> list[dict]:
    """The US commercial crude balance, one entry per week, oldest first.

    For each week with production, imports, exports and refinery inputs, plus
    commercial stocks for that week and the week before:
      flow_balance_kbd          production + imports - exports - refinery inputs
      implied_stock_change_kbbl seven days of that flow
      reported_stock_change_kbbl stocks minus last week's stocks
      unexplained_kbbl          reported minus implied
    When Strategic Petroleum Reserve stocks are there for both weeks, also:
      spr_stock_change_kbbl     SPR stocks minus last week's
      total_stock_change_kbbl   reported (commercial) change plus the SPR change
      unexplained_incl_spr_kbbl total change minus implied
      adjustment_plus_transfers_kbd that residual per day, rounded. It equals
                                the two lines that close EIA's weekly balance
                                (Table 1), which its API does not carry weekly:
                                "transfers to crude oil supply" (steady, about
                                600-850 thousand b/d) plus the "adjustment"
    Otherwise those four are None. A week with any other piece missing is skipped.
    From EIA's monthly transfers (published about two months late), when a
    month ending on or before the week is there:
      transfers_baseline_month  that latest month, YYYY-MM
      transfers_baseline_kbd    its transfers, thousand b/d
      adjustment_estimate_kbd   adjustment_plus_transfers_kbd minus the
                                baseline: a rough weekly adjustment, since the
                                week's transfers differ from that month's
    Otherwise None. When a value was published more than once, the latest
    published_at wins. Records of other series are ignored.
    """
    latest: dict[tuple[str, str], dict] = {}
    monthly: dict[str, dict] = {}  # transfers, keyed by the month's last day
    for record in records:
        if record.get("series_id") == CRUDE_TRANSFERS_MONTHLY:
            if record.get("unit") != TRANSFERS_UNIT:
                raise ValueError(
                    f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {TRANSFERS_UNIT!r}"
                )
            end = record["observation_period"]["end"]
            if end not in monthly or _parse(record["published_at"]) > _parse(monthly[end]["published_at"]):
                monthly[end] = record
            continue
        known = CRUDE_BALANCE_SERIES.get(record.get("series_id"))
        if known is None:
            continue
        kind, unit = known
        if record.get("unit") != unit:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {unit!r}")
        key = (kind, record["observation_period"]["end"])
        if key not in latest or _parse(record["published_at"]) > _parse(latest[key]["published_at"]):
            latest[key] = record

    weeks = []
    for week in sorted({end for kind, end in latest if kind == "stocks"}):
        prior = (date.fromisoformat(week) - timedelta(days=DAYS_PER_WEEK)).isoformat()
        needed = [(kind, week) for kind in ("stocks", "production", "imports", "exports", "refinery_inputs")]
        needed.append(("stocks", prior))
        if any(key not in latest for key in needed):
            continue
        value = {kind: latest[(kind, week)]["value"] for kind, _ in needed[:5]}
        flow = value["production"] + value["imports"] - value["exports"] - value["refinery_inputs"]
        reported = value["stocks"] - latest[("stocks", prior)]["value"]
        implied = flow * DAYS_PER_WEEK
        spr_change = total = unexplained_spr = None
        spr_keys = [("spr_stocks", week), ("spr_stocks", prior)]
        if all(key in latest for key in spr_keys):
            spr_change = latest[spr_keys[0]]["value"] - latest[spr_keys[1]]["value"]
            total = reported + spr_change
            unexplained_spr = -balance_residual(implied, 0, 0, 0, 0, total)
            needed += spr_keys
        per_day = None if unexplained_spr is None else round(unexplained_spr / DAYS_PER_WEEK)
        ids = [latest[key]["record_id"] for key in needed]
        baseline = baseline_month = estimate = None
        months = [end for end in monthly if end <= week]
        if months:
            chosen = monthly[max(months)]
            baseline, baseline_month = chosen["value"], max(months)[:7]
            ids.append(chosen["record_id"])
            if per_day is not None:
                estimate = per_day - baseline
        weeks.append({
            "week_ending": week,
            "flow_balance_kbd": flow,
            "implied_stock_change_kbbl": implied,
            "reported_stock_change_kbbl": reported,
            # balance_residual gives implied minus reported; this is the other way round.
            "unexplained_kbbl": -balance_residual(implied, 0, 0, 0, 0, reported),
            "spr_stock_change_kbbl": spr_change,
            "total_stock_change_kbbl": total,
            "unexplained_incl_spr_kbbl": unexplained_spr,
            "adjustment_plus_transfers_kbd": per_day,
            "transfers_baseline_month": baseline_month,
            "transfers_baseline_kbd": baseline,
            "adjustment_estimate_kbd": estimate,
            "records": ids,
        })
    return weeks


# EIA weekly regional crude series: the name each gets and the unit it must carry.
REGIONAL_CRUDE_SERIES = {
    "PET.W_EPC0_SAX_YCUOK_MBBL.W": ("cushing_stocks_kbbl", "cushing_change_kbbl", "thousand barrels"),
    "PET.WCESTP31.W": ("padd3_stocks_kbbl", "padd3_change_kbbl", "thousand barrels"),
    "PET.WCEIMP32.W": ("padd3_imports_kbd", "padd3_imports_change_kbd", "thousand b/d"),
    "PET.WCRRIP32.W": ("padd3_refinery_input_kbd", "padd3_refinery_input_change_kbd", "thousand b/d"),
}


# Weeks for the multi-week regional figures. Ask Ray (2026-12-10): one week
# misleads. Four is a first choice; ray_b193674462 may change it.
REGIONAL_LOOKBACK_WEEKS = 4


def weekly_regional_crude(records: Iterable[dict]) -> list[dict]:
    """Cushing and Gulf Coast (PADD 3) crude, one entry per week, oldest first.

    For each week with all four series:
      cushing_stocks_kbbl, padd3_stocks_kbbl     crude stocks excluding the SPR
      padd3_imports_kbd                          commercial crude imports
      padd3_refinery_input_kbd                   refiner net input of crude
    and, for each, a week-on-week change (the *_change_* keys): this week minus
    the week seven days before, or None when that week is missing.
    Over REGIONAL_LOOKBACK_WEEKS (four) weeks, since one week misleads:
      cushing_change_4w_kbbl, padd3_change_4w_kbbl   this week's stocks minus
                                  those four weeks before (None if that week is missing)
      padd3_imports_avg_4w_kbd, padd3_refinery_input_avg_4w_kbd   the average
                                  of this week and the three before (None unless
                                  all four weeks are there)
    These line up where SPR barrels can go; they do not say which way they went.
    When a value was published more than once, the latest published_at wins.
    Records of other series are ignored; a wrong unit raises ValueError.
    """
    latest: dict[tuple[str, str], dict] = {}
    for record in records:
        known = REGIONAL_CRUDE_SERIES.get(record.get("series_id"))
        if known is None:
            continue
        if record.get("unit") != known[2]:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {known[2]!r}")
        key = (record["series_id"], record["observation_period"]["end"])
        if key not in latest or _parse(record["published_at"]) > _parse(latest[key]["published_at"]):
            latest[key] = record

    rows = []
    for week in sorted({end for _, end in latest}):
        if any((series, week) not in latest for series in REGIONAL_CRUDE_SERIES):
            continue
        day = date.fromisoformat(week)
        prior = (day - timedelta(days=DAYS_PER_WEEK)).isoformat()
        span = [(day - timedelta(days=DAYS_PER_WEEK * n)).isoformat() for n in range(REGIONAL_LOOKBACK_WEEKS)]
        start = (day - timedelta(days=DAYS_PER_WEEK * REGIONAL_LOOKBACK_WEEKS)).isoformat()
        row: dict = {"week_ending": week}
        ids = []
        for series, (level, change, unit) in REGIONAL_CRUDE_SERIES.items():
            now = latest[(series, week)]
            before = latest.get((series, prior))
            row[level] = now["value"]
            row[change] = _difference(now["value"], before["value"]) if before else None
            used = [now, before]
            if unit == STOCK_UNIT:
                earlier = latest.get((series, start))
                row[level.replace("_stocks_", "_change_4w_")] = (
                    _difference(now["value"], earlier["value"]) if earlier else None
                )
                used.append(earlier)
            else:
                weeks = [latest.get((series, w)) for w in span]
                complete = None not in weeks
                row[level.replace("_kbd", "_avg_4w_kbd")] = (
                    _tenth(sum(r["value"] for r in weeks) / len(weeks)) if complete else None
                )
                if complete:
                    used += weeks
            for record in used:
                if record is not None and record["record_id"] not in ids:
                    ids.append(record["record_id"])
        row["records"] = ids
        rows.append(row)
    return rows


# Seasonal comparison for the regional figures (Ask Ray ray_b193674462): a
# calendar window of +/- 17 days around the target date in each prior year
# (five Fridays a year), over five years and a longer ten.
SEASONAL_WINDOW_DAYS = 17
SEASONAL_YEARS = (5, 10)
SEASONAL_TRIM = 0.1  # share dropped from each end for the trimmed mean
SEASONAL_METRICS = (
    "cushing_change_kbbl", "cushing_change_4w_kbbl",
    "padd3_change_kbbl", "padd3_change_4w_kbbl",
    "padd3_imports_kbd", "padd3_refinery_input_kbd",
)


def regional_seasonal(
    records: Iterable[dict], *, years: tuple[int, ...] = SEASONAL_YEARS, excluded: dict | None = None,
) -> dict | None:
    """How the latest regional week compares with the same time of year before.

    Uses the rows of weekly_regional_crude. For the latest week, each metric in
    SEASONAL_METRICS (Cushing and Gulf Coast stock changes, weekly and four-week;
    Gulf Coast imports and refinery input, levels) is set against every week of
    prior years whose Friday is within SEASONAL_WINDOW_DAYS of the target date
    moved back 1..N years, for each N in `years`. Each baseline gives:
      n, years (prior years with at least one week), first_year, last_year,
      mean, median, trimmed_mean (10% cut from each end), stdev (sample),
      deviation_from_mean, deviation_from_median (actual minus each),
      deviation_in_stdevs ((actual - mean) / stdev; None if stdev is 0 or missing).
    Statistics are None when n is too small for them. This shows whether a figure
    is seasonally unusual; it has no adjustment for maintenance, exports,
    hurricanes or outages and uses no futures prices.
    `excluded` ({location: {week_ending: [disruption ids]}}, from
    core.disruptions.regional_exclusions) leaves disrupted weeks out of the
    baseline; see _without_disrupted. The latest actual is always kept, and the
    result then gains `disruptions`: excluded_weeks (count per location) and
    latest_week (the ids that touched the latest week, by location).
    Only the latest week's record ids are listed; the history is in the store.
    Returns None when there is no complete regional week.
    """
    if any(n < 1 for n in years):
        raise ValueError("years must be at least 1")
    excluded = _checked_exclusions(excluded)
    rows = weekly_regional_crude(records)
    if not rows:
        return None
    latest = rows[-1]
    target = date.fromisoformat(latest["week_ending"])
    by_day = {date.fromisoformat(row["week_ending"]): row for row in _without_disrupted(rows, excluded)}

    metrics = {}
    for metric in SEASONAL_METRICS:
        actual = latest[metric]
        by_year = _prior_windows(by_day, target, metric, max(years))
        baselines = {}
        for span in years:
            seen = [(_years_back(target, back + 1).year, value)
                    for back, values in enumerate(by_year[:span]) for value in values]
            baselines[f"{span}y"] = _seasonal_stats(actual, seen)
        metrics[metric] = {"actual": actual, "baselines": baselines}

    out = {
        "week_ending": latest["week_ending"],
        "window_days": SEASONAL_WINDOW_DAYS,
        "metrics": metrics,
        "records": list(latest["records"]),
    }
    if excluded is not None:
        out["disruptions"] = {
            "excluded_weeks": _excluded_counts(excluded),
            "latest_week": _touched(excluded, [latest["week_ending"]], by_week=False),
        }
    return out


def _prior_windows(by_day: dict, target: date, metric: str, span: int) -> list[list[float]]:
    """The metric's values in the seasonal window 1..span years before target.

    One list per year back (index 0 = one year back). Only earlier years are
    read, never the target's own year, so an expected value built from these
    is out of sample. Rows are looked up by date, so this stays fast.
    """
    out = []
    for back in range(1, span + 1):
        centre = _years_back(target, back)
        values = []
        for offset in range(-SEASONAL_WINDOW_DAYS, SEASONAL_WINDOW_DAYS + 1):
            row = by_day.get(centre + timedelta(days=offset))
            if row is not None and row[metric] is not None:
                values.append(row[metric])
        out.append(values)
    return out


SEASONAL_ESTIMATORS = ("mean", "median", "trimmed_mean")


def _estimates(values: list[float]) -> dict:
    """Mean, median and 10% trimmed mean of the values (None if there are none)."""
    if not values:
        return {name: None for name in SEASONAL_ESTIMATORS}
    ordered = sorted(values)
    n = len(ordered)
    cut = int(n * SEASONAL_TRIM)
    return {
        "mean": statistics.mean(ordered),
        "median": statistics.median(ordered),
        "trimmed_mean": statistics.mean(ordered[cut:n - cut]),
    }


# Out-of-sample test of the seasonal baseline (Ask Ray ray_b193674462: choose
# the method by rolling out-of-sample forecasting). A pick needs at least a
# year of weeks tested on the same targets for every span.
BACKTEST_MIN_WEEKS = 52


def regional_seasonal_backtest(
    records: Iterable[dict], *, years: tuple[int, ...] = SEASONAL_YEARS, min_weeks: int = BACKTEST_MIN_WEEKS,
    excluded: dict | None = None,
) -> dict | None:
    """How well each seasonal baseline would have forecast past regional weeks.

    Every week of weekly_regional_crude is a target. For each metric in
    SEASONAL_METRICS and each span N in `years`, the expected value is the mean,
    median and trimmed mean of the same calendar window (+/- SEASONAL_WINDOW_DAYS)
    in the N years before the target, so only earlier years are used. A target
    counts for a span only when each of those N years has at least one week in
    the window and the target's own value is known. Error = actual - expected.
    Per metric:
      by_span      for each span: weeks tested, and per estimator bias (mean
                   error; positive means the baseline was too low), mae (mean
                   absolute error) and rmse (root mean squared error)
      same_targets the same figures on only the targets every span can test, so
                   5y and 10y are compared on the same weeks
      chosen       the span and estimator with the lowest mae on same_targets
                   (ties go to the shorter span, then mean, median, trimmed
                   mean), or None when same_targets has fewer than min_weeks
    The history is today's EIA values (latest at retrieval), not first releases,
    so this measures the baseline method, not what was known each week.
    With `excluded` (as in regional_seasonal), disrupted weeks leave the
    baselines and are skipped as targets too, so the errors measure accuracy in
    normal operations; the result then gains `disruptions.excluded_weeks`.
    Only the latest week's record ids are listed. None without a regional week.
    """
    if any(n < 1 for n in years):
        raise ValueError("years must be at least 1")
    excluded = _checked_exclusions(excluded)
    all_rows = weekly_regional_crude(records)
    if not all_rows:
        return None
    rows = _without_disrupted(all_rows, excluded)
    by_day = {date.fromisoformat(row["week_ending"]): row for row in rows}
    longest = max(years)

    metrics = {}
    tested_days: list[str] = []
    for metric in SEASONAL_METRICS:
        errors = {span: [] for span in years}  # span -> [(week, {estimator: error})]
        for row in rows:
            actual = row[metric]
            if actual is None:
                continue
            target = date.fromisoformat(row["week_ending"])
            by_year = _prior_windows(by_day, target, metric, longest)
            for span in years:
                if not all(by_year[:span]):
                    continue
                expected = _estimates([v for values in by_year[:span] for v in values])
                errors[span].append(
                    (row["week_ending"], {name: actual - value for name, value in expected.items()})
                )
                tested_days.append(row["week_ending"])

        common = set.intersection(*({week for week, _ in errors[span]} for span in years))
        same = {"weeks": len(common)}
        for span in years:
            same[f"{span}y"] = _error_stats([e for week, e in errors[span] if week in common])
        chosen = None
        if common and len(common) >= min_weeks:
            best = None
            for span in years:
                for name in SEASONAL_ESTIMATORS:
                    mae = same[f"{span}y"][name]["mae"]
                    if best is None or mae < best[0]:
                        best = (mae, span, name)
            chosen = {"span": f"{best[1]}y", "estimator": best[2], "mae": best[0], "weeks": len(common)}
        metrics[metric] = {
            "by_span": {f"{span}y": {"weeks": len(errors[span]), **_error_stats([e for _, e in errors[span]])}
                        for span in years},
            "same_targets": same,
            "chosen": chosen,
        }

    out = {
        "week_ending": rows[-1]["week_ending"],
        "first_target": min(tested_days) if tested_days else None,
        "last_target": max(tested_days) if tested_days else None,
        "window_days": SEASONAL_WINDOW_DAYS,
        "min_weeks": min_weeks,
        "metrics": metrics,
        "records": list(rows[-1]["records"]),
    }
    if excluded is not None:
        out["disruptions"] = {"excluded_weeks": _excluded_counts(excluded)}
    return out


def _error_stats(errors: list[dict]) -> dict:
    out = {}
    for name in SEASONAL_ESTIMATORS:
        values = [e[name] for e in errors]
        if not values:
            out[name] = {"bias": None, "mae": None, "rmse": None}
            continue
        out[name] = {
            "bias": _rounded(statistics.mean(values)),
            "mae": _rounded(statistics.mean(abs(v) for v in values)),
            "rmse": _rounded(math.sqrt(statistics.mean(v * v for v in values))),
        }
    return out


# Weeks summed for the cumulative surprise: one week misleads (Ask Ray).
SURPRISE_WEEKS = (3, 4)
SURPRISE_METRICS = ("cushing_change_kbbl", "padd3_change_kbbl")


def regional_seasonal_surprise(
    records: Iterable[dict], *, years: tuple[int, ...] = SEASONAL_YEARS, backtest: dict | None = None,
    excluded: dict | None = None,
) -> dict | None:
    """Cumulative seasonal surprise in Cushing and Gulf Coast stocks.

    For the last 3 and 4 weeks up to the latest regional week, sums the weekly
    stock change (actual) and, for each span and estimator, the weekly change
    minus its seasonal expected value from earlier years only (surprise; negative
    means stocks drew more, or built less, than usual for the season).
    A sum is None unless every week in it is there with a known change and, for
    the surprise, at least one earlier-year value. `chosen` repeats the 3- and
    4-week surprise of the span and estimator regional_seasonal_backtest picked
    (computed here when not passed in), or is None when it picked none.
    This is against the season, not against analyst expectations, and has no
    adjustment for maintenance, exports, hurricanes or outages.
    With `excluded` (as in regional_seasonal), disrupted weeks leave the
    expected values (and the backtest computed here); the weeks summed keep
    their actual changes, and `disruptions.weeks_summed` names any of them a
    disruption touched ({location: {week: [ids]}}).
    Cites the records of the weeks summed. None without a regional week.
    """
    if any(n < 1 for n in years):
        raise ValueError("years must be at least 1")
    excluded = _checked_exclusions(excluded)
    rows = weekly_regional_crude(records)
    if not rows:
        return None
    if backtest is None:
        backtest = regional_seasonal_backtest(records, years=years, excluded=excluded)
    by_day = {date.fromisoformat(row["week_ending"]): row for row in rows}
    baseline_days = {date.fromisoformat(row["week_ending"]): row for row in _without_disrupted(rows, excluded)}
    latest = date.fromisoformat(rows[-1]["week_ending"])
    longest = max(SURPRISE_WEEKS)
    recent = [by_day.get(latest - timedelta(days=DAYS_PER_WEEK * k)) for k in range(longest)]

    metrics = {}
    for metric in SURPRISE_METRICS:
        weekly = []  # newest first: (actual, {span: {estimator: actual - expected}}) or None
        for row in recent:
            if row is None or row[metric] is None:
                weekly.append(None)
                continue
            by_year = _prior_windows(baseline_days, date.fromisoformat(row["week_ending"]), metric, max(years))
            gaps = {}
            for span in years:
                expected = _estimates([v for values in by_year[:span] for v in values])
                gaps[f"{span}y"] = {
                    name: None if value is None else row[metric] - value for name, value in expected.items()
                }
            weekly.append((row[metric], gaps))

        entry = {}
        for count in SURPRISE_WEEKS:
            part = weekly[:count]
            complete = None not in part
            surprise = {}
            for span in years:
                surprise[f"{span}y"] = {}
                for name in SEASONAL_ESTIMATORS:
                    values = [gaps[f"{span}y"][name] for _, gaps in part] if complete else [None]
                    surprise[f"{span}y"][name] = None if None in values else _rounded(sum(values))
            entry[f"{count}w"] = {
                "actual": _rounded(sum(actual for actual, _ in part)) if complete else None,
                "surprise": surprise,
            }
        pick = backtest["metrics"][metric]["chosen"]
        entry["chosen"] = None if pick is None else {
            "span": pick["span"],
            "estimator": pick["estimator"],
            **{f"{count}w": entry[f"{count}w"]["surprise"][pick["span"]][pick["estimator"]]
               for count in SURPRISE_WEEKS},
        }
        metrics[metric] = entry

    ids = []
    for row in recent:
        for record_id in (row or {}).get("records", []):
            if record_id not in ids:
                ids.append(record_id)
    out = {
        "week_ending": rows[-1]["week_ending"],
        "weeks": list(SURPRISE_WEEKS),
        "metrics": metrics,
        "records": ids,
    }
    if excluded is not None:
        summed = [row["week_ending"] for row in recent if row is not None]
        out["disruptions"] = {
            "excluded_weeks": _excluded_counts(excluded),
            "weeks_summed": _touched(excluded, summed, by_week=True),
        }
    return out


# Which disruption ledger location each regional figure belongs to.
DISRUPTION_LOCATIONS = ("cushing", "gulf_coast")
# Two versions disagree a lot when they differ by at least half a seasonal
# standard deviation of the version with disruptions removed.
DISRUPTION_GAP_STDEVS = 0.5


def regional_disruption_check(
    records: Iterable[dict], excluded: dict, *, years: tuple[int, ...] = SEASONAL_YEARS,
    min_weeks: int = BACKTEST_MIN_WEEKS,
) -> dict | None:
    """The seasonal figures with every week and with disruptions removed, side by side.

    `excluded` is {location: {week_ending: [disruption ids]}} from
    core.disruptions.regional_exclusions. Gives excluded_weeks (count per
    location) and latest_week (ids touching the latest week). When no week is
    excluded the two versions are the same, so seasonal, backtest and surprise
    are None. Otherwise, per metric:
      seasonal   per span: n, mean, median, deviation_in_stdevs for all_weeks and
                 removed; large_gap when the means or medians differ by at least
                 DISRUPTION_GAP_STDEVS of the removed version's stdev
      backtest   the chosen span and estimator of each version; pick_differs
      surprise   the chosen 3- and 4-week surprise of each version; large_gap
                 when they differ by at least DISRUPTION_GAP_STDEVS of the removed
                 version's weekly stdev (at its chosen span) times the square
                 root of the weeks summed
    large_gap is None when a number it needs is missing. large_gaps lists every
    gap flagged, e.g. "seasonal padd3_change_kbbl 10y". Cites the latest week.
    None without a regional week.
    """
    excluded = _checked_exclusions(excluded)
    rows = weekly_regional_crude(records)
    if not rows:
        return None
    latest = rows[-1]
    counts = _excluded_counts(excluded)
    out = {
        "week_ending": latest["week_ending"],
        "excluded_weeks": counts,
        "latest_week": _touched(excluded, [latest["week_ending"]], by_week=False),
        "seasonal": None,
        "backtest": None,
        "surprise": None,
        "large_gaps": [],
        "records": list(latest["records"]),
    }
    if not any(counts.values()):
        return out

    seasonal = [regional_seasonal(records, years=years),
                regional_seasonal(records, years=years, excluded=excluded)]
    backtest = [regional_seasonal_backtest(records, years=years, min_weeks=min_weeks),
                regional_seasonal_backtest(records, years=years, min_weeks=min_weeks, excluded=excluded)]
    surprise = [regional_seasonal_surprise(records, years=years, backtest=backtest[0]),
                regional_seasonal_surprise(records, years=years, backtest=backtest[1], excluded=excluded)]
    gaps = out["large_gaps"]

    out["seasonal"] = {}
    for metric in SEASONAL_METRICS:
        out["seasonal"][metric] = {}
        for span in years:
            every, removed = (s["metrics"][metric]["baselines"][f"{span}y"] for s in seasonal)
            differences = [_difference(every[key], removed[key]) for key in ("mean", "median")]
            gap = None if None in differences else max(abs(d) for d in differences)
            flag = _large_gap(gap, removed["stdev"])
            out["seasonal"][metric][f"{span}y"] = {
                "all_weeks": {key: every[key] for key in ("n", "mean", "median", "deviation_in_stdevs")},
                "removed": {key: removed[key] for key in ("n", "mean", "median", "deviation_in_stdevs")},
                "large_gap": flag,
            }
            if flag:
                gaps.append(f"seasonal {metric} {span}y")

    out["backtest"] = {}
    for metric in SEASONAL_METRICS:
        picks = [b["metrics"][metric]["chosen"] for b in backtest]
        out["backtest"][metric] = {
            "all_weeks": picks[0],
            "removed": picks[1],
            "pick_differs": None if None in picks else
            (picks[0]["span"], picks[0]["estimator"]) != (picks[1]["span"], picks[1]["estimator"]),
        }

    out["surprise"] = {}
    for metric in SURPRISE_METRICS:
        every, removed = (s["metrics"][metric]["chosen"] for s in surprise)
        stdev = None
        if removed is not None:
            stdev = seasonal[1]["metrics"][metric]["baselines"][removed["span"]]["stdev"]
        out["surprise"][metric] = {}
        for count in SURPRISE_WEEKS:
            a = None if every is None else every[f"{count}w"]
            b = None if removed is None else removed[f"{count}w"]
            gap = _difference(a, b)
            flag = _large_gap(None if gap is None else abs(gap),
                              None if stdev is None else stdev * math.sqrt(count))
            out["surprise"][metric][f"{count}w"] = {"all_weeks": a, "removed": b, "large_gap": flag}
            if flag:
                gaps.append(f"surprise {metric} {count}w")
    return out


def regional_disruption_sensitivity(
    records: Iterable[dict], scenarios: dict, *, years: tuple[int, ...] = SEASONAL_YEARS,
    min_weeks: int = BACKTEST_MIN_WEEKS,
) -> dict | None:
    """How much the seasonal answer depends on how disruptions are defined.

    `scenarios` is {name: {location: {week_ending: [ids]}}}, e.g. from
    core.disruptions.sensitivity_exclusions. "all_weeks" (nothing removed) comes
    first. Per scenario: excluded_weeks (count per location) and same_as, the
    earlier scenario with exactly the same weeks removed (its figures are not
    repeated), or None. A scenario of its own also gives:
      seasonal   deviation_in_stdevs of the latest week, per metric and span
      chosen     the backtest's pick per metric, e.g. "10y median", or None
      surprise   the chosen 3- and 4-week cumulative surprise per stock metric
    sensitive lists the figures that move a lot across scenarios:
      "seasonal <metric> <span>" when deviation_in_stdevs ranges over at least
      DISRUPTION_GAP_STDEVS; "surprise <metric> <n>w" when the chosen surprise
      ranges over at least DISRUPTION_GAP_STDEVS of the smallest weekly stdev
      among the scenarios (at each one's chosen span) times the square root of n.
    Cites the latest week. None without a regional week.
    """
    rows = weekly_regional_crude(records)
    if not rows:
        return None
    named = {"all_weeks": None}
    for name, excluded in scenarios.items():
        named[name] = _checked_exclusions(excluded)

    out: dict = {}
    seen: dict = {}  # frozen exclusion weeks -> first scenario name
    stdevs: dict = {}  # name -> {metric: weekly stdev at the chosen span}
    for name, excluded in named.items():
        key = None if excluded is None or not any(excluded.values()) else tuple(
            (location, tuple(sorted(excluded[location]))) for location in DISRUPTION_LOCATIONS
        )
        counts = _excluded_counts(excluded) if excluded is not None else {loc: 0 for loc in DISRUPTION_LOCATIONS}
        if key in seen:
            out[name] = {"excluded_weeks": counts, "same_as": seen[key]}
            continue
        seen[key] = name
        seasonal = regional_seasonal(records, years=years, excluded=excluded)
        backtest = regional_seasonal_backtest(records, years=years, min_weeks=min_weeks, excluded=excluded)
        surprise = regional_seasonal_surprise(records, years=years, backtest=backtest, excluded=excluded)
        chosen = {metric: backtest["metrics"][metric]["chosen"] for metric in SEASONAL_METRICS}
        out[name] = {
            "excluded_weeks": counts,
            "same_as": None,
            "seasonal": {
                metric: {f"{span}y": seasonal["metrics"][metric]["baselines"][f"{span}y"]["deviation_in_stdevs"]
                         for span in years}
                for metric in SEASONAL_METRICS
            },
            "chosen": {metric: None if pick is None else f"{pick['span']} {pick['estimator']}"
                       for metric, pick in chosen.items()},
            "surprise": {
                metric: {f"{count}w": None if surprise["metrics"][metric]["chosen"] is None
                         else surprise["metrics"][metric]["chosen"][f"{count}w"] for count in SURPRISE_WEEKS}
                for metric in SURPRISE_METRICS
            },
        }
        stdevs[name] = {
            metric: None if chosen[metric] is None
            else seasonal["metrics"][metric]["baselines"][chosen[metric]["span"]]["stdev"]
            for metric in SURPRISE_METRICS
        }

    own = [entry for entry in out.values() if entry["same_as"] is None]
    sensitive = []
    for metric in SEASONAL_METRICS:
        for span in years:
            values = [e["seasonal"][metric][f"{span}y"] for e in own]
            spread = _spread(values)
            if spread is not None and spread > 0 and spread >= DISRUPTION_GAP_STDEVS:
                sensitive.append(f"seasonal {metric} {span}y")
    for metric in SURPRISE_METRICS:
        scales = [s[metric] for s in stdevs.values() if s[metric] is not None]
        for count in SURPRISE_WEEKS:
            spread = _spread([e["surprise"][metric][f"{count}w"] for e in own])
            if spread is None or not scales:
                continue
            if _large_gap(spread, min(scales) * math.sqrt(count)):
                sensitive.append(f"surprise {metric} {count}w")

    return {
        "week_ending": rows[-1]["week_ending"],
        "scenarios": out,
        "sensitive": sensitive,
        "records": list(rows[-1]["records"]),
    }


# Year-end window (E2c, from Ask Ray ray_d18c792ec3): Gulf Coast refiners draw
# crude stocks into December 31 (a tax-driven draw) and rebuild in January.
# Each season is lined up on its year-end week, the Friday from December 25 to
# 31; the start is five weeks before (a Friday from November 20 to 26) and the
# January rebuild is the four weeks after.
YEAR_END_DRAW_WEEKS = 5
YEAR_END_REBUILD_WEEKS = 4
YEAR_END_LOCATIONS = {  # name -> (stock figure, disruption ledger location)
    "padd3": ("padd3_stocks_kbbl", "gulf_coast"),
    "cushing": ("cushing_stocks_kbbl", "cushing"),
}


def regional_year_end(
    records: Iterable[dict], *, years: tuple[int, ...] = SEASONAL_YEARS, excluded: dict | None = None,
) -> dict | None:
    """This season's year-end stock path at PADD 3 and Cushing against prior seasons.

    Uses the rows of weekly_regional_crude. Only while the latest week is within
    the window, from four weeks before the year-end week to four weeks after it;
    otherwise None. Gives season (the year of the December 31), start_week,
    year_end_week, weeks_from_year_end of the latest week and phase ("draw" up
    to the year-end week, "rebuild" after). Per location (padd3, cushing):
      path               each week so far after the start: week_ending,
                         weeks_from_year_end, change_kbbl (stocks minus those of
                         the start week) and baselines
      draw_to_year_end   start week to the year-end week
      january_rebuild    year-end week to four weeks after it
    For the two whole-season figures, actual is None until its last week is in.
    Baselines, per span of N prior seasons: n, seasons (the years used),
    median, min, max, deviation_from_median, position (below_range,
    within_range or above_range; None without an actual or a prior season).
    A prior season is lined up by
    weeks from its own year-end week, so dates match within three days.
    `excluded` ({location: {week_ending: [ids]}}) leaves out a prior season's
    figure when any week it sums (after the start, up to its week) is
    excluded; PADD 3 uses gulf_coast, Cushing cushing. This season's figures
    are kept, and the result gains `disruptions`: excluded_weeks (count per
    location) and this_season (the excluded weeks in this season so far).
    Cites the start and latest weeks. The draw itself stays in the seasonal
    baseline: this says whether this season's draw is unusual, not why.
    """
    if any(n < 1 for n in years):
        raise ValueError("years must be at least 1")
    excluded = _checked_exclusions(excluded)
    rows = weekly_regional_crude(records)
    if not rows:
        return None
    latest = rows[-1]
    day = date.fromisoformat(latest["week_ending"])
    season = day.year if day.month >= 7 else day.year - 1
    year_end = _year_end_week(season)
    gap = (day - year_end).days
    k_now = gap // DAYS_PER_WEEK
    if gap % DAYS_PER_WEEK or not -YEAR_END_DRAW_WEEKS < k_now <= YEAR_END_REBUILD_WEEKS:
        return None
    by_day = {date.fromisoformat(row["week_ending"]): row for row in rows}
    start = by_day.get(_season_week(season, -YEAR_END_DRAW_WEEKS))
    if start is None:
        return None
    steps = range(-YEAR_END_DRAW_WEEKS + 1, k_now + 1)
    this_weeks = [_season_week(season, k).isoformat() for k in steps]

    locations = {}
    for name, (figure, place) in YEAR_END_LOCATIONS.items():
        weeks_out = set() if excluded is None else set(excluded[place])

        def change(s: int, k_from: int, k_to: int, prior: bool):
            first = by_day.get(_season_week(s, k_from))
            last = by_day.get(_season_week(s, k_to))
            if first is None or last is None:
                return None
            if prior and any(_season_week(s, k).isoformat() in weeks_out for k in range(k_from + 1, k_to + 1)):
                return None
            return _difference(last[figure], first[figure])

        def baselines(actual, k_from: int, k_to: int) -> dict:
            out = {}
            for span in years:
                seen = [(s, change(s, k_from, k_to, True)) for s in range(season - span, season)]
                out[f"{span}y"] = _range_stats(actual, [(s, v) for s, v in seen if v is not None])
            return out

        path = []
        for k in steps:
            if _season_week(season, k) not in by_day:
                continue
            actual = change(season, -YEAR_END_DRAW_WEEKS, k, False)
            path.append({
                "week_ending": _season_week(season, k).isoformat(),
                "weeks_from_year_end": k,
                "change_kbbl": actual,
                "baselines": baselines(actual, -YEAR_END_DRAW_WEEKS, k),
            })
        draw = change(season, -YEAR_END_DRAW_WEEKS, 0, False) if k_now >= 0 else None
        rebuild = change(season, 0, YEAR_END_REBUILD_WEEKS, False) if k_now >= YEAR_END_REBUILD_WEEKS else None
        locations[name] = {
            "path": path,
            "draw_to_year_end": {"actual": draw, "baselines": baselines(draw, -YEAR_END_DRAW_WEEKS, 0)},
            "january_rebuild": {"actual": rebuild, "baselines": baselines(rebuild, 0, YEAR_END_REBUILD_WEEKS)},
        }

    ids = list(start["records"])
    ids += [i for i in latest["records"] if i not in ids]
    out = {
        "week_ending": latest["week_ending"],
        "season": season,
        "start_week": start["week_ending"],
        "year_end_week": year_end.isoformat(),
        "weeks_from_year_end": k_now,
        "phase": "draw" if k_now <= 0 else "rebuild",
        "locations": locations,
        "records": ids,
    }
    if excluded is not None:
        out["disruptions"] = {
            "excluded_weeks": _excluded_counts(excluded),
            "this_season": _touched(excluded, this_weeks, by_week=True),
        }
    return out


def _year_end_week(season: int) -> date:
    """The Friday from December 25 to 31 of the season's year."""
    day = date(season, 12, 25)
    return day + timedelta(days=(4 - day.weekday()) % 7)


def _season_week(season: int, k: int) -> date:
    return _year_end_week(season) + timedelta(days=DAYS_PER_WEEK * k)


def _range_stats(actual, seen: list[tuple[int, float]]) -> dict:
    values = [value for _, value in seen]
    median = statistics.median(values) if values else None
    return {
        "n": len(values),
        "seasons": [s for s, _ in seen],
        "median": _rounded(median),
        "min": _rounded(min(values)) if values else None,
        "max": _rounded(max(values)) if values else None,
        "deviation_from_median": _rounded(_difference(actual, median)),
        "position": None if actual is None or not values else
        "below_range" if actual < min(values) else "above_range" if actual > max(values) else "within_range",
    }


def _spread(values: list):
    """Largest minus smallest of the known values; None with fewer than two."""
    known = [v for v in values if v is not None]
    return max(known) - min(known) if len(known) >= 2 else None


def _large_gap(gap, scale):
    if gap is None or scale is None:
        return None
    return gap > 0 and gap >= DISRUPTION_GAP_STDEVS * scale


def _checked_exclusions(excluded: dict | None) -> dict | None:
    """Every location present (empty when not given); an unknown one raises ValueError."""
    if excluded is None:
        return None
    unknown = sorted(set(excluded) - set(DISRUPTION_LOCATIONS))
    if unknown:
        raise ValueError(f"unknown disruption location: {', '.join(unknown)}")
    return {location: dict(excluded.get(location) or {}) for location in DISRUPTION_LOCATIONS}


def _figure_location(metric: str) -> str:
    return "cushing" if metric.startswith("cushing_") else "gulf_coast"


def _without_disrupted(rows: list[dict], excluded: dict | None) -> list[dict]:
    """Copies of the rows with each seasonal figure a disruption touched set to None.

    Cushing figures use Cushing exclusions, PADD 3 figures Gulf Coast ones. A
    weekly figure is out when its week is excluded; a four-week figure (*_4w_*)
    when any of its four weeks is. Without exclusions the rows are returned as is.
    """
    if excluded is None:
        return rows
    out = []
    for row in rows:
        day = date.fromisoformat(row["week_ending"])
        clean = dict(row)
        for metric in SEASONAL_METRICS:
            count = REGIONAL_LOOKBACK_WEEKS if "_4w_" in metric else 1
            weeks = excluded[_figure_location(metric)]
            if any((day - timedelta(days=DAYS_PER_WEEK * k)).isoformat() in weeks for k in range(count)):
                clean[metric] = None
        out.append(clean)
    return out


def _excluded_counts(excluded: dict) -> dict:
    return {location: len(excluded[location]) for location in DISRUPTION_LOCATIONS}


def _touched(excluded: dict, weeks: list[str], *, by_week: bool) -> dict:
    """The exclusions among `weeks`, by location (locations with none left out).

    by_week: {location: {week: ids}}; otherwise {location: ids} for one week.
    """
    out = {}
    for location in DISRUPTION_LOCATIONS:
        hits = {week: list(excluded[location][week]) for week in sorted(weeks) if week in excluded[location]}
        if hits:
            out[location] = hits if by_week else [i for ids in hits.values() for i in ids]
    return out


def _years_back(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)


def _seasonal_stats(actual, seen: list[tuple[int, float]]) -> dict:
    values = [value for _, value in seen]
    year_list = sorted({year for year, _ in seen})
    n = len(values)
    estimates = _estimates(values)
    mean, median, trimmed = estimates["mean"], estimates["median"], estimates["trimmed_mean"]
    stdev = statistics.stdev(values) if n >= 2 else None
    in_stdevs = None
    if actual is not None and mean is not None and stdev:
        in_stdevs = round((actual - mean) / stdev, 1)
    return {
        "n": n,
        "years": len(year_list),
        "first_year": year_list[0] if year_list else None,
        "last_year": year_list[-1] if year_list else None,
        "mean": _rounded(mean),
        "median": _rounded(median),
        "trimmed_mean": _rounded(trimmed),
        "stdev": _rounded(stdev),
        "deviation_from_mean": _rounded(_difference(actual, mean)),
        "deviation_from_median": _rounded(_difference(actual, median)),
        "deviation_in_stdevs": in_stdevs,
    }


def _rounded(value):
    """Round to 0.1 and turn a whole float into an int, so 900.0 reads 900."""
    if value is None:
        return None
    value = round(float(value), 1)
    return int(value) if value.is_integer() else value


# EIA daily spot price series for the Brent-WTI spread.
BRENT_SPOT = "PET.RBRTE.D"
WTI_SPOT = "PET.RWTC.D"
SPOT_UNIT = "USD/bbl"


def daily_brent_wti_spread(records: Iterable[dict]) -> list[dict]:
    """Brent minus WTI spot, one entry per day that has both prices, oldest first.

    Each entry: date, brent_usd_bbl, wti_usd_bbl, spread_usd_bbl (rounded to the
    cent), change_from_prior_usd_bbl (against the previous day that had both
    prices; None for the first), and the two record ids. When a price was
    published more than once, the latest published_at wins. Other series are
    ignored; a spot price in another unit is refused.
    """
    latest: dict[tuple[str, str], dict] = {}
    for record in records:
        series = record.get("series_id")
        if series not in (BRENT_SPOT, WTI_SPOT):
            continue
        if record.get("unit") != SPOT_UNIT:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {SPOT_UNIT!r}")
        key = (series, record["observation_period"]["end"])
        if key not in latest or _parse(record["published_at"]) > _parse(latest[key]["published_at"]):
            latest[key] = record

    days = []
    previous = None
    for day in sorted({end for _, end in latest}):
        brent = latest.get((BRENT_SPOT, day))
        wti = latest.get((WTI_SPOT, day))
        if brent is None or wti is None:
            continue
        value = round(spread(brent["value"], wti["value"]), 2)
        days.append({
            "date": day,
            "brent_usd_bbl": brent["value"],
            "wti_usd_bbl": wti["value"],
            "spread_usd_bbl": value,
            "change_from_prior_usd_bbl": None if previous is None else round(value - previous, 2),
            "records": [brent["record_id"], wti["record_id"]],
        })
        previous = value
    return days


# Typed-in expectations for the EIA commercial crude stock change (steward/weekly_estimates.py).
API_CRUDE_CHANGE = "API.WSR.CRUDE_STOCK_CHANGE"
CONSENSUS_CRUDE_CHANGE = "CONSENSUS.PET.WCESTUS1.W.CHANGE"
COMMERCIAL_STOCKS = "PET.WCESTUS1.W"
STOCK_UNIT = "thousand barrels"


def weekly_stock_surprise(records: Iterable[dict]) -> list[dict]:
    """How EIA's crude stock change compared with what was expected, per week, oldest first.

    One entry for each week that has an API figure or a consensus. All values
    are commercial crude stock changes in thousand barrels:
      api_kbbl, consensus_kbbl   the typed-in figures (None when missing)
      eia_change_kbbl            EIA stocks minus the week before (None until both are out)
      api_minus_consensus_kbbl   API's surprise, known Tuesday evening
      eia_minus_consensus_kbbl   EIA's surprise, known Wednesday
      eia_minus_api_kbbl         how far EIA landed from API
    A surprise is None when either side is missing. Negative means a bigger draw
    (or smaller build) than expected. When a value was published more than once,
    the latest published_at wins.
    """
    wanted = (API_CRUDE_CHANGE, CONSENSUS_CRUDE_CHANGE, COMMERCIAL_STOCKS)
    latest: dict[tuple[str, str], dict] = {}
    for record in records:
        series = record.get("series_id")
        if series not in wanted:
            continue
        if record.get("unit") != STOCK_UNIT:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {STOCK_UNIT!r}")
        key = (series, record["observation_period"]["end"])
        if key not in latest or _parse(record["published_at"]) > _parse(latest[key]["published_at"]):
            latest[key] = record

    weeks = []
    for week in sorted({end for series, end in latest if series != COMMERCIAL_STOCKS}):
        api = latest.get((API_CRUDE_CHANGE, week))
        consensus = latest.get((CONSENSUS_CRUDE_CHANGE, week))
        prior = (date.fromisoformat(week) - timedelta(days=DAYS_PER_WEEK)).isoformat()
        stocks = [latest.get((COMMERCIAL_STOCKS, week)), latest.get((COMMERCIAL_STOCKS, prior))]
        eia = stocks[0]["value"] - stocks[1]["value"] if all(stocks) else None
        values = {
            "api": api["value"] if api else None,
            "consensus": consensus["value"] if consensus else None,
            "eia": eia,
        }
        weeks.append({
            "week_ending": week,
            "api_kbbl": values["api"],
            "consensus_kbbl": values["consensus"],
            "eia_change_kbbl": eia,
            "api_minus_consensus_kbbl": _difference(values["api"], values["consensus"]),
            "eia_minus_consensus_kbbl": _difference(eia, values["consensus"]),
            "eia_minus_api_kbbl": _difference(eia, values["api"]),
            "records": [r["record_id"] for r in (api, consensus, *(stocks if eia is not None else [])) if r],
        })
    return weeks


def _difference(a, b):
    return None if a is None or b is None else a - b


CL_SERIES_PREFIX = "NYMEX.CL."


CURVE_MONTHS = 6


def daily_cl_curve(records: Iterable[dict]) -> list[dict]:
    """WTI futures curve (CL M1 to M6) per day, oldest first, with three spreads.

    M1 is the earliest contract month that settled that day; M2 to M6 are the
    months after it. An expired contract has no more settlements, so the roll
    needs no calendar. The curve stops at the first missing month, so a contract
    that failed to load never lets a later one take its place. A day without both
    M1 and M2 is skipped.

    Each entry: date; curve, a list of {position, contract, usd_bbl};
    m1_minus_m2_usd_bbl, m2_minus_m3_usd_bbl (None without M3) and
    m1_minus_m6_usd_bbl (None without M6), rounded to the cent, positive meaning
    backwardation (prompt barrels dearer than later ones). M2-M3 checks whether a
    move in M1-M2 is only the front month (an expiry distortion, say);
    rolled (True when M1 is a different contract from the previous day's);
    change_from_prior_m1_m2_usd_bbl, change_from_prior_m2_m3_usd_bbl and
    change_from_prior_m1_m6_usd_bbl (None on the first day, across a roll, or
    when either day lacks the spread); and the
    record ids. When a settlement was published more than once, the latest
    published_at wins.
    """
    latest: dict[tuple[str, str], dict] = {}
    for record in records:
        if not str(record.get("series_id", "")).startswith(CL_SERIES_PREFIX):
            continue
        contract = record.get("contract") or {}
        if contract.get("root") != "CL" or not contract.get("contract_month"):
            continue
        if record.get("unit") != SPOT_UNIT:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {SPOT_UNIT!r}")
        key = (record["observation_period"]["end"], contract["contract_month"])
        if key not in latest or _parse(record["published_at"]) > _parse(latest[key]["published_at"]):
            latest[key] = record

    days = []
    previous = None
    for day in sorted({day for day, _ in latest}):
        month = min(m for d, m in latest if d == day)
        chain = []
        while (day, month) in latest and len(chain) < CURVE_MONTHS:
            chain.append(latest[(day, month)])
            month = _next_month(month)
        if len(chain) < 2:
            continue
        m1_m2 = round(calendar_spread(chain[0]["value"], chain[1]["value"]), 2)
        m2_m3 = round(calendar_spread(chain[1]["value"], chain[2]["value"]), 2) if len(chain) >= 3 else None
        m1_m6 = round(calendar_spread(chain[0]["value"], chain[-1]["value"]), 2) if len(chain) == CURVE_MONTHS else None
        front = chain[0]["contract"]["contract_month"]
        rolled = previous is not None and previous["front"] != front
        comparable = previous is not None and not rolled
        days.append({
            "date": day,
            "curve": [
                {"position": f"M{i}", "contract": r["contract"]["contract_month"], "usd_bbl": r["value"]}
                for i, r in enumerate(chain, start=1)
            ],
            "m1_minus_m2_usd_bbl": m1_m2,
            "m2_minus_m3_usd_bbl": m2_m3,
            "m1_minus_m6_usd_bbl": m1_m6,
            "rolled": rolled,
            "change_from_prior_m1_m2_usd_bbl": round(m1_m2 - previous["m1_m2"], 2) if comparable else None,
            "change_from_prior_m2_m3_usd_bbl": (
                round(m2_m3 - previous["m2_m3"], 2)
                if comparable and m2_m3 is not None and previous["m2_m3"] is not None else None
            ),
            "change_from_prior_m1_m6_usd_bbl": (
                round(m1_m6 - previous["m1_m6"], 2)
                if comparable and m1_m6 is not None and previous["m1_m6"] is not None else None
            ),
            "records": [r["record_id"] for r in chain],
        })
        previous = {"front": front, "m1_m2": m1_m2, "m2_m3": m2_m3, "m1_m6": m1_m6}
    return days


def _next_month(month: str) -> str:
    """The month after: 2026-12 gives 2027-01."""
    year, number = int(month[:4]), int(month[5:7])
    return f"{year + number // 12:04d}-{number % 12 + 1:02d}"


SPR_STOCKS = "PET.WCSSTUS1.W"
SPR_VOLUME_PREFIX = "DOE.SPR."
# A proposed release has no awarded volume yet; a revoked one delivers nothing.
SPR_PACE_SKIPPED = ("proposed", "revoked")


def spr_delivery_pace(records: Iterable[dict], events: Iterable[dict]) -> list[dict]:
    """How fast each SPR release is leaving the reserve against its schedule.

    For each spr_release event (not proposed or revoked) with a delivery window
    and a volume, compares an even delivery over the window with EIA's weekly
    SPR stocks (PET.WCSSTUS1.W). One entry per event, in event_id order:
      release_type, authority, earliest_return_month, latest_return_month
                                  from the event's spr_terms (release_type from
                                  the volume series when there are none): an
                                  exchange or loan comes back in those months
      grades, sites               crude streams (sweet, sour) and SPR sites the
                                  release offered, from spr_terms; None when unread
      volume_kbbl                 the latest-published DOE volume among the
                                  event's sources (award or typed-in notice)
      delivery_start, delivery_end, window_days (both ends counted)
      expected_pace_kbd           volume / window_days
      latest_spr_week             the latest EIA SPR week
      phase                       not_started, in_window or window_ended
      days_elapsed                window days up to latest_spr_week
      expected_delivered_kbbl     expected_pace times days_elapsed
      baseline_week               the last SPR week ending before the window
      spr_draw_kbbl               baseline stocks minus latest stocks (positive:
                                  barrels left the reserve)
      observed_pace_kbd           spr_draw / days_elapsed
      shortfall_kbbl              expected minus drawn (positive: behind schedule)
      remaining_kbbl              volume minus drawn
      days_left_in_window         window days after latest_spr_week
      required_pace_kbd           remaining / days left (None when none are left)
      days_to_finish_at_observed_pace  remaining / observed pace (None unless
                                  the reserve is falling)
      overlapping_events          other releases whose windows overlap this one
    The draw is the whole reserve's change: overlapping releases, exchange
    returns and purchases all move it. So for a release that overlaps another,
    observed pace, shortfall, remaining, required pace and days to finish are
    None; spr_combined_pace compares the releases together. Without a baseline week (or before the window opens)
    the draw and what depends on it are None. Kbd and kbbl figures that are not
    whole are rounded to 0.1. When a value was published more than once, the
    latest published_at wins. Pass records and events already cut to the same
    as_of (point_in_time, events_as_of).
    """
    records = list(records)
    stocks = _spr_stocks(records)
    if not stocks:
        return []
    latest_week = max(stocks)
    latest_day = date.fromisoformat(latest_week)
    releases = _spr_releases(records, events)

    rows = []
    for event, (start, end), chosen in releases:
        overlaps = sorted(
            other["event_id"] for other, (s, e), _ in releases
            if other["event_id"] != event["event_id"] and s <= end and start <= e
        )
        amount = chosen["value"]
        window_days = (end - start).days + 1
        pace = amount / window_days
        elapsed = max(0, (min(latest_day, end) - start).days + 1)
        if latest_day < start:
            phase = "not_started"
        elif latest_day < end:
            phase = "in_window"
        else:
            phase = "window_ended"
        days_left = window_days - elapsed
        ids = [chosen["record_id"]]

        before = [week for week in stocks if date.fromisoformat(week) < start]
        baseline = max(before) if before and elapsed else None
        draw = observed = shortfall = required = finish = None
        remaining = amount if elapsed == 0 else None
        if baseline is not None:
            draw = stocks[baseline]["value"] - stocks[latest_week]["value"]
            ids += [stocks[baseline]["record_id"], stocks[latest_week]["record_id"]]
        if baseline is not None and not overlaps:
            observed = draw / elapsed
            shortfall = pace * elapsed - draw
            remaining = amount - draw
            required = remaining / days_left if days_left else None
            finish = remaining / observed if observed > 0 else None
        elif overlaps and elapsed:
            remaining = None

        terms = event.get("spr_terms") or {}
        rows.append({
            "event_id": event["event_id"],
            "title": event.get("title"),
            "status": event.get("status"),
            "release_type": terms.get("release_type") or _release_type(chosen["series_id"]),
            "authority": terms.get("authority", "unknown"),
            "earliest_return_month": terms.get("earliest_return_month"),
            "latest_return_month": terms.get("latest_return_month"),
            "grades": terms.get("grades"),
            "sites": terms.get("sites"),
            "volume_kbbl": amount,
            "delivery_start": start.isoformat(),
            "delivery_end": end.isoformat(),
            "window_days": window_days,
            "expected_pace_kbd": _tenth(pace),
            "latest_spr_week": latest_week,
            "phase": phase,
            "days_elapsed": elapsed,
            "expected_delivered_kbbl": _tenth(pace * elapsed),
            "baseline_week": baseline,
            "spr_draw_kbbl": draw,
            "observed_pace_kbd": _tenth(observed),
            "shortfall_kbbl": _tenth(shortfall),
            "remaining_kbbl": _tenth(remaining),
            "days_left_in_window": days_left,
            "required_pace_kbd": _tenth(required),
            "days_to_finish_at_observed_pace": _tenth(finish),
            "overlapping_events": overlaps,
            "records": ids,
        })
    return rows


def spr_combined_pace(records: Iterable[dict], events: Iterable[dict], week: str | None = None) -> dict | None:
    """All SPR releases under way, compared together with the reserve's draw.

    Overlapping releases share one draw, so only their sum can be checked. Takes
    the releases spr_delivery_pace would show whose window has begun by the
    latest SPR week (or by week, an earlier SPR week ending, to read the figure
    as it stood then). baseline_week is the last SPR week ending before the
    earliest of those windows. Returns:
      event_ids, baseline_week, latest_spr_week
      expected_delivered_kbbl  each release's even pace times its window days
                               up to the latest week, added up
      spr_draw_kbbl            baseline stocks minus latest stocks
      shortfall_kbbl           expected minus drawn (positive: behind schedule)
      remaining_kbbl           their volumes added up, minus the draw
      last_delivery_end        the latest window end among them
      days_left_to_last_end    days after the latest week up to that end
      required_pace_kbd        remaining / days_left_to_last_end: the pace that
                               finishes them all by the last deadline (None once
                               it has passed). Releases ending earlier can need
                               more. Compare it with the pace the reserve is
                               drawing, not with a capacity: none is in the data.
      records
    None with fewer than two such releases (spr_delivery_pace covers one),
    without a baseline week, or when week has no SPR figure. Exchange returns
    and purchases also move the draw. Rounded to 0.1.
    """
    raw = _combined(list(records), events, week)
    if raw is None:
        return None
    return {
        "event_ids": raw["event_ids"],
        "baseline_week": raw["baseline_week"],
        "latest_spr_week": raw["latest_spr_week"],
        "expected_delivered_kbbl": _tenth(raw["expected"]),
        "spr_draw_kbbl": raw["draw"],
        "shortfall_kbbl": _tenth(raw["expected"] - raw["draw"]),
        "remaining_kbbl": _tenth(raw["total"] - raw["draw"]),
        "last_delivery_end": raw["last_delivery_end"],
        "days_left_to_last_end": raw["days_left"],
        "required_pace_kbd": _tenth(_required_pace(raw)),
        "records": raw["records"],
    }


def _required_pace(raw: dict):
    """Remaining barrels over the days left to the last window's end, or None."""
    return (raw["total"] - raw["draw"]) / raw["days_left"] if raw["days_left"] else None


def spr_shortfall_change(records: Iterable[dict], events: Iterable[dict]) -> dict | None:
    """How the combined SPR shortfall moved over the latest EIA week.

    Compares spr_combined_pace at the latest SPR week with the same figure at
    the week seven days before. Returns:
      event_ids, latest_spr_week, prior_spr_week
      shortfall_kbbl, prior_shortfall_kbbl   the two combined shortfalls
      scheduled_in_week_kbbl  barrels the even schedules had due in the week
      drawn_in_week_kbbl      barrels the reserve fell by in the week
      change_kbbl             scheduled minus drawn: the shortfall's change.
                              Positive widens it, negative narrows it.
      week_vs_schedule        slower (widening), faster (narrowing, catch-up)
                              or on_schedule
      weeks_widening          weeks in a row, up to the latest, that the
                              shortfall grew; counting stops at a week that did
                              not, or that cannot be compared. Three or four is a
                              flag to look into, not proof of a lasting delay.
      drawn_pace_kbd          drawn_in_week / 7
      required_pace_kbd       as in spr_combined_pace: the pace that finishes by
                              the last window's end
      records
    A shortfall that narrows is catch-up; one that keeps widening week after
    week points to a lasting delay. The draw is the whole reserve's change, so
    exchange returns and purchases move it too. None when either week has no
    combined figure, the week before is missing, or the two weeks cover
    different releases or baselines (a release that just began is not a change
    in pace). Rounded to 0.1.
    """
    records = list(records)
    events = list(events)
    pair = _week_pair(records, events, None)
    if pair is None:
        return None
    now, before = pair
    scheduled = now["expected"] - before["expected"]
    drawn = now["draw"] - before["draw"]
    change = _change(now, before)
    if change > 0:
        pace = "slower"
    elif change < 0:
        pace = "faster"
    else:
        pace = "on_schedule"
    widening = 0
    while pair is not None and _change(*pair) > 0:
        widening += 1
        pair = _week_pair(records, events, pair[1]["latest_spr_week"])
    return {
        "event_ids": now["event_ids"],
        "latest_spr_week": now["latest_spr_week"],
        "prior_spr_week": before["latest_spr_week"],
        "shortfall_kbbl": _tenth(now["expected"] - now["draw"]),
        "prior_shortfall_kbbl": _tenth(before["expected"] - before["draw"]),
        "scheduled_in_week_kbbl": _tenth(scheduled),
        "drawn_in_week_kbbl": _tenth(drawn),
        "change_kbbl": _tenth(change),
        "week_vs_schedule": pace,
        "weeks_widening": widening,
        "drawn_pace_kbd": _tenth(drawn / DAYS_PER_WEEK),
        "required_pace_kbd": _tenth(_required_pace(now)),
        "records": now["records"] + [i for i in before["records"] if i not in now["records"]],
    }


def spr_allocation_scenarios(records: Iterable[dict], events: Iterable[dict]) -> dict | None:
    """Two ways to split the shared SPR draw between overlapping releases.

    Scenarios, not facts: a shared draw shows combined execution, not which
    release was delivered first, and no rule says the earlier deadline gets
    priority (Ask Ray, ray_49e9d5c3fa). Takes the releases and draw of
    spr_combined_pace. Returns latest_spr_week, spr_draw_kbbl, records and two
    lists, one row per release:
      earliest_deadline_first  the draw fills releases in order of window end
                               (then event_id), each up to its volume
      in_proportion            the draw is split in proportion to the barrels
                               each schedule had due by the latest week
    Each row: event_id, delivery_end, assigned_draw_kbbl, remaining_kbbl
    (volume minus assigned), window_ended, days_left_in_window,
    required_pace_kbd (remaining / days left; None once the window has ended)
    and owed_after_window_kbbl (what is left after the window closed; None while
    it is open). Barrels owed after a window closed are unresolved: neither moved
    into a later window nor cancelled. In earliest_deadline_first, any draw
    beyond all the volumes is left unassigned. None when spr_combined_pace is
    None. Rounded to 0.1.
    """
    raw = _combined(list(records), events, None)
    if raw is None:
        return None
    latest_day = date.fromisoformat(raw["latest_spr_week"])
    releases = raw["releases"]

    def rows(assigned: dict[str, float]) -> list[dict]:
        out = []
        for release in releases:
            remaining = release["volume"] - assigned[release["event_id"]]
            days_left = max(0, (release["end"] - latest_day).days)
            ended = days_left == 0
            out.append({
                "event_id": release["event_id"],
                "delivery_end": release["end"].isoformat(),
                "assigned_draw_kbbl": _tenth(assigned[release["event_id"]]),
                "remaining_kbbl": _tenth(remaining),
                "window_ended": ended,
                "days_left_in_window": days_left,
                "required_pace_kbd": None if ended else _tenth(remaining / days_left),
                "owed_after_window_kbbl": _tenth(remaining) if ended else None,
            })
        return out

    left, first = raw["draw"], {}
    for release in sorted(releases, key=lambda r: (r["end"], r["event_id"])):
        take = min(max(left, 0), release["volume"])
        first[release["event_id"]] = take
        left -= take
    due = sum(r["due"] for r in releases)
    share = {r["event_id"]: raw["draw"] * r["due"] / due if due else 0 for r in releases}
    return {
        "latest_spr_week": raw["latest_spr_week"],
        "spr_draw_kbbl": raw["draw"],
        "earliest_deadline_first": rows(first),
        "in_proportion": rows(share),
        "records": raw["records"],
    }


def _week_pair(records: list[dict], events: list[dict], week: str | None) -> tuple[dict, dict] | None:
    """_combined at week (None: the latest) and at the week seven days before.

    None unless both exist and cover the same releases and baseline.
    """
    now = _combined(records, events, week)
    if now is None:
        return None
    prior_week = (date.fromisoformat(now["latest_spr_week"]) - timedelta(days=DAYS_PER_WEEK)).isoformat()
    before = _combined(records, events, prior_week)
    if (before is None or before["event_ids"] != now["event_ids"]
            or before["baseline_week"] != now["baseline_week"]):
        return None
    return now, before


def _change(now: dict, before: dict) -> float:
    """How much the shortfall grew from before to now (scheduled minus drawn)."""
    return (now["expected"] - before["expected"]) - (now["draw"] - before["draw"])


def _combined(records: list[dict], events: Iterable[dict], week: str | None) -> dict | None:
    """spr_combined_pace before rounding: expected, draw and total stay exact."""
    stocks = _spr_stocks(records)
    if week is not None:
        stocks = {w: r for w, r in stocks.items() if w <= week}
        if week not in stocks:
            return None
    if not stocks:
        return None
    latest_week = max(stocks)
    latest_day = date.fromisoformat(latest_week)
    begun = [item for item in _spr_releases(records, events) if item[1][0] <= latest_day]
    if len(begun) < 2:
        return None
    earliest = min(start for _, (start, _end), _ in begun)
    before = [w for w in stocks if date.fromisoformat(w) < earliest]
    if not before:
        return None
    baseline = max(before)
    expected = total = 0
    releases = []
    for event, (start, end), chosen in begun:
        days = (min(latest_day, end) - start).days + 1
        due = chosen["value"] / ((end - start).days + 1) * days
        expected += due
        total += chosen["value"]
        releases.append({"event_id": event["event_id"], "end": end, "volume": chosen["value"], "due": due})
    last_end = max(end for _, (_start, end), _ in begun)
    return {
        "event_ids": [event["event_id"] for event, _, _ in begun],
        "baseline_week": baseline,
        "latest_spr_week": latest_week,
        "last_delivery_end": last_end.isoformat(),
        "days_left": max(0, (last_end - latest_day).days),
        "expected": expected,
        "releases": releases,
        "draw": stocks[baseline]["value"] - stocks[latest_week]["value"],
        "total": total,
        "records": [chosen["record_id"] for _, _, chosen in begun]
        + [stocks[baseline]["record_id"], stocks[latest_week]["record_id"]],
    }


def _spr_stocks(records: list[dict]) -> dict[str, dict]:
    """EIA weekly SPR stock records by week ending; the latest published wins."""
    stocks: dict[str, dict] = {}
    for record in records:
        if record.get("series_id") != SPR_STOCKS:
            continue
        if record.get("unit") != STOCK_UNIT:
            raise ValueError(f"{record.get('record_id')}: unit {record.get('unit')!r}, expected {STOCK_UNIT!r}")
        week = record["observation_period"]["end"]
        if week not in stocks or _parse(record["published_at"]) > _parse(stocks[week]["published_at"]):
            stocks[week] = record
    return stocks


def _spr_releases(records: list[dict], events: Iterable[dict]) -> list[tuple[dict, tuple[date, date], dict]]:
    """(event, (start, end), volume record) for each SPR release with both, by event_id.

    Leaves out proposed and revoked releases. The volume is the latest-published
    DOE quantity in thousand barrels among the event's sources.
    """
    by_id: dict[str, dict] = {}
    for record in records:
        by_id.setdefault(record.get("record_id"), record)
    releases = []
    for event in events:
        if event.get("instrument") != "spr_release" or event.get("status") in SPR_PACE_SKIPPED:
            continue
        window = _delivery_window(event)
        volumes = [
            by_id[source] for source in event.get("primary_sources", [])
            if source in by_id
            and str(by_id[source].get("series_id", "")).startswith(SPR_VOLUME_PREFIX)
            and by_id[source].get("observation_type") == "quantity"
            and by_id[source].get("unit") == STOCK_UNIT
        ]
        if window is None or not volumes:
            continue
        chosen = max(volumes, key=lambda r: _parse(r["published_at"]))
        releases.append((event, window, chosen))
    return sorted(releases, key=lambda item: item[0]["event_id"])


def spr_scheduled_week(pace_rows: Sequence[dict]) -> dict | None:
    """Barrels the SPR releases are due to deliver in the next EIA week.

    Takes the rows of spr_delivery_pace. The next EIA week is the seven days
    after their latest_spr_week. For each release with window days in that week:
      days_in_week     window days inside the week
      scheduled_kbbl   volume / window_days for each of those days (even delivery)
      catch_up_kbbl    remaining / days_left_in_window for each of those days:
                       the pace needed to finish on time. None when that pace is
                       unknown or the release overlaps another, since the
                       reserve's draw is then shared.
    Totals: scheduled_kbbl, and catch_up_kbbl (None if any release lacks one).
    Delivered barrels may go to commercial stocks (PET.WCESTUS1.W), to refinery
    runs or to exports; this is what leaves the reserve, not what lands in stocks.
    Barrels still owed after a window closed are not counted. None when no
    release is due in the week. Rounded to 0.1.
    """
    if not pace_rows:
        return None
    based_on = date.fromisoformat(pace_rows[0]["latest_spr_week"])
    first, last = based_on + timedelta(days=1), based_on + timedelta(days=DAYS_PER_WEEK)
    by_event, ids = [], []
    for row in pace_rows:
        start, end = date.fromisoformat(row["delivery_start"]), date.fromisoformat(row["delivery_end"])
        days = (min(end, last) - max(start, first)).days + 1
        if days <= 0:
            continue
        catch_up = None
        if row["required_pace_kbd"] is not None and not row["overlapping_events"]:
            catch_up = row["remaining_kbbl"] / row["days_left_in_window"] * days
        by_event.append({
            "event_id": row["event_id"],
            "days_in_week": days,
            "scheduled_kbbl": row["volume_kbbl"] / row["window_days"] * days,
            "catch_up_kbbl": catch_up,
        })
        ids += [i for i in row["records"] if i not in ids]
    if not by_event:
        return None
    catch_ups = [item["catch_up_kbbl"] for item in by_event]
    return {
        "week_ending": last.isoformat(),
        "based_on_spr_week": based_on.isoformat(),
        "scheduled_kbbl": _tenth(sum(item["scheduled_kbbl"] for item in by_event)),
        "catch_up_kbbl": None if None in catch_ups else _tenth(sum(catch_ups)),
        "by_event": [
            {**item, "scheduled_kbbl": _tenth(item["scheduled_kbbl"]), "catch_up_kbbl": _tenth(item["catch_up_kbbl"])}
            for item in by_event
        ],
        "records": ids,
    }


def spr_delivery_months(pace_rows: Sequence[dict], curve_days: Sequence[dict]) -> dict | None:
    """Barrels the SPR releases still have scheduled, by delivery month, on the CL curve.

    Takes the rows of spr_delivery_pace and the days of daily_cl_curve. From the
    day after latest_spr_week to each window's end, an even schedule
    (volume / window_days a day) is added up by calendar month. Each month:
      month            YYYY-MM
      scheduled_kbbl   barrels due that month, all releases
      by_event         event_id, days and scheduled_kbbl for each release
      curve_position   where that month's CL contract sits on the latest curve
                       day: M1 to M6; expired when the month is before M1 (its
                       contract no longer trades, so no futures month holds
                       those barrels); None when past the curve or with no curve
    Also based_on_spr_week, curve_date (None without a curve) and records.
    The CL contract for a month delivers at Cushing in that month; SPR barrels
    are Gulf Coast crude, so the match is in timing, not location. Barrels
    already behind schedule are in no month: when they come is unresolved
    (Ask Ray, ray_2918db9d9b). None when nothing is left to schedule.
    Rounded to 0.1.
    """
    if not pace_rows:
        return None
    based_on = date.fromisoformat(pace_rows[0]["latest_spr_week"])
    months: dict[str, list[dict]] = {}
    ids: list[str] = []
    for row in pace_rows:
        start = max(date.fromisoformat(row["delivery_start"]), based_on + timedelta(days=1))
        end = date.fromisoformat(row["delivery_end"])
        if start > end:
            continue
        daily = row["volume_kbbl"] / row["window_days"]
        day = start
        while day <= end:
            month_end = min(end, _next_month_start(day) - timedelta(days=1))
            days = (month_end - day).days + 1
            months.setdefault(day.strftime("%Y-%m"), []).append(
                {"event_id": row["event_id"], "days": days, "scheduled_kbbl": daily * days}
            )
            day = month_end + timedelta(days=1)
        ids += [i for i in row["records"] if i not in ids]
    if not months:
        return None

    latest = max(curve_days, key=lambda d: d["date"]) if curve_days else None
    positions = {p["contract"]: p["position"] for p in latest["curve"]} if latest else {}
    front = latest["curve"][0]["contract"] if latest and latest["curve"] else None
    if latest:
        ids += [i for i in latest["records"] if i not in ids]
    out = []
    for month in sorted(months):
        if month in positions:
            position = positions[month]
        elif front is not None and month < front:
            position = "expired"
        else:
            position = None
        out.append({
            "month": month,
            "scheduled_kbbl": _tenth(sum(e["scheduled_kbbl"] for e in months[month])),
            "by_event": [{**e, "scheduled_kbbl": _tenth(e["scheduled_kbbl"])} for e in months[month]],
            "curve_position": position,
        })
    return {
        "based_on_spr_week": based_on.isoformat(),
        "curve_date": latest["date"] if latest else None,
        "months": out,
        "records": ids,
    }


def _next_month_start(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _release_type(series_id: str) -> str:
    """sale, exchange or loan from a DOE volume series such as DOE.SPR.EXCHANGE.AWARDED."""
    kind = series_id[len(SPR_VOLUME_PREFIX):].split(".")[0].lower()
    return kind if kind in ("sale", "exchange", "loan") else "unknown"


def _delivery_window(event: dict) -> tuple[date, date] | None:
    """(start, end) from expected_lags.delivery_window "YYYY-MM-DD to YYYY-MM-DD", or None."""
    text = (event.get("expected_lags") or {}).get("delivery_window")
    parts = text.split(" to ") if isinstance(text, str) else []
    try:
        start, end = (date.fromisoformat(part.strip()) for part in parts)
    except ValueError:
        return None
    return (start, end) if start <= end else None


def _tenth(value):
    """Round to 0.1, keeping whole numbers and None as they are."""
    if value is None or float(value).is_integer():
        return value
    return round(value, 1)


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


def events_as_of(events: Iterable[dict], cutoff: datetime) -> list[dict]:
    """The event ledger as it stood at the cutoff.

    Keeps only history entries dated at or before the cutoff, and sets the
    status to the last one kept. An event with no entry by then is left out.
    The inputs are not changed.
    """
    if cutoff.tzinfo is None:
        raise ValueError("cutoff must be timezone-aware")
    kept = []
    for event in events:
        history = [h for h in event.get("history", []) if _parse(h["at"]) <= cutoff]
        if not history:
            continue
        kept.append({**event, "history": history, "status": history[-1]["status"]})
    return kept
