"""Tier-1 deterministic calculations.

These are the rulebook and the scoreboard: the agents may explain these numbers,
but only this code computes them. Change only with a passing test.
"""
from __future__ import annotations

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
    """WTI futures curve (CL M1 to M6) per day, oldest first, with two spreads.

    M1 is the earliest contract month that settled that day; M2 to M6 are the
    months after it. An expired contract has no more settlements, so the roll
    needs no calendar. The curve stops at the first missing month, so a contract
    that failed to load never lets a later one take its place. A day without both
    M1 and M2 is skipped.

    Each entry: date; curve, a list of {position, contract, usd_bbl};
    m1_minus_m2_usd_bbl and m1_minus_m6_usd_bbl (None without M6), rounded to the
    cent, positive meaning backwardation (prompt barrels dearer than later ones);
    rolled (True when M1 is a different contract from the previous day's);
    change_from_prior_m1_m2_usd_bbl and change_from_prior_m1_m6_usd_bbl (None on
    the first day, across a roll, or when either day lacks the spread); and the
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
            "m1_minus_m6_usd_bbl": m1_m6,
            "rolled": rolled,
            "change_from_prior_m1_m2_usd_bbl": round(m1_m2 - previous["m1_m2"], 2) if comparable else None,
            "change_from_prior_m1_m6_usd_bbl": (
                round(m1_m6 - previous["m1_m6"], 2)
                if comparable and m1_m6 is not None and previous["m1_m6"] is not None else None
            ),
            "records": [r["record_id"] for r in chain],
        })
        previous = {"front": front, "m1_m2": m1_m2, "m1_m6": m1_m6}
    return days


def _next_month(month: str) -> str:
    """The month after: 2026-12 gives 2027-01."""
    year, number = int(month[:4]), int(month[5:7])
    return f"{year + number // 12:04d}-{number % 12 + 1:02d}"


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
