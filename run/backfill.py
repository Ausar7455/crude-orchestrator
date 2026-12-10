"""Save years of Cushing and Gulf Coast weekly history: `python -m run.backfill`.

It reads EIA_API_KEY from .env, asks EIA for the four regional weekly series
(Cushing stocks, Gulf Coast stocks, Gulf Coast imports and refinery runs) over
the last `--years` years (10 by default), and appends them to the store.

A week the store already holds for a series, from the weekly run or an earlier
backfill, is skipped: the store is append-only and the weekly run's
first-release figure is the better record. The history is for core/ (seasonal
comparisons); the weekly run does not send it to the models.

The EIA call is free. This command never calls a model and never places an order.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from run.main import ROOT, _save_new, load_env_file
from steward.eia import EASTERN, EiaError, fetch_regional_history
from store import Store

fetch_history = fetch_regional_history

DEFAULT_YEARS = 10
# Twenty years of four weekly series is ~4,200 rows, inside EIA's 5000-row limit.
MAX_YEARS = 20


def main(
    argv: list[str] | None = None,
    *,
    env_path: Path | str | None = None,
    environ: dict[str, str] | None = None,
    fetch=None,
    now: datetime | None = None,
) -> int:
    """Fetch and save the regional history. Returns a process code."""
    parser = argparse.ArgumentParser(
        description="Save years of Cushing and Gulf Coast weekly crude history from EIA. No model call."
    )
    parser.add_argument("--years", type=_years, default=DEFAULT_YEARS,
                        help=f"How many years back to fetch (1 to {MAX_YEARS}, default {DEFAULT_YEARS}).")
    parser.add_argument("--store", default=str(ROOT / "store" / "research.db"),
                        help="SQLite file for evidence and forecasts.")
    args = parser.parse_args(argv)

    clock = now or datetime.now(timezone.utc)
    values = os.environ if environ is None else environ
    load_env_file(ROOT / ".env" if env_path is None else env_path, values)
    api_key = values.get("EIA_API_KEY", "").strip()
    if not api_key:
        print("EIA_API_KEY is missing. Add it to .env.", file=sys.stderr)
        return 1

    end = clock.astimezone(EASTERN).date()
    start = _years_before(end, args.years)
    try:
        result = (fetch or fetch_history)(api_key=api_key, retrieved_at=clock, start=start, end=end)
    except EiaError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    with Store(args.store) as store:
        stored = {(r["series_id"], r["observation_period"]["end"]) for r in store.evidence()}
        new = [r for r in result.records if (r["series_id"], r["observation_period"]["end"]) not in stored]
        saved, _ = _save_new(store, new)

    already = len(result.records) - len(new)
    print(f"Saved {saved} history records from {start} to {end} ({already} already stored).")
    problems = [f"EIA rejected {row['period']}: {row['reason']}" for row in result.rejected]
    problems += list(result.open_issues)
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if result.open_issues else 0


def _years(text: str) -> int:
    value = int(text)
    if not 1 <= value <= MAX_YEARS:
        raise argparse.ArgumentTypeError(f"years must be 1 to {MAX_YEARS}")
    return value


def _years_before(day: date, years: int) -> date:
    """The same calendar day `years` earlier; 29 February becomes the 28th."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


if __name__ == "__main__":
    raise SystemExit(main())
