"""Type this week's API and consensus crude figures in under a minute.

    .venv\\Scripts\\python -m run.enter_estimates

It opens the two free calendar pages in your browser, suggests the right week,
and asks for two numbers in million barrels, as the pages print them (-2.1 or
-2.100M; press Enter to skip one). It adds them to store/weekly_estimates.yaml
with the time you typed them, and the next `python -m run` saves them as
evidence. A figure already typed for that week is not asked again.

The Windows reminder runs this every Tuesday at 5 pm, and again on Wednesday
at 9 am with --only-if-missing, which closes at once if the week is done.
--no-browser skips opening the pages.

Your browser fetches the pages; this program never touches the network.
"""
from __future__ import annotations

import argparse
import re
import webbrowser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from steward.weekly_estimates import BadEntry, FIGURES, build_record, entry_name, read_entries

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "store" / "weekly_estimates.yaml"
EASTERN = ZoneInfo("America/New_York")
ALREADY_DONE = 3  # exit code for --only-if-missing when nothing is missing

# Free pages that show each number. Change a link here if a site moves it.
PAGES = {
    "api": "https://www.investing.com/economic-calendar/api-weekly-crude-stock-656",
    "consensus": "https://www.investing.com/economic-calendar/eia-crude-oil-inventories-75",
}
QUESTIONS = {
    "api": "API crude stock change (the 'Actual' on the API page), million barrels",
    "consensus": "Consensus for Wednesday's EIA crude change (the 'Forecast' on the EIA page), million barrels",
}
HEADER = """\
# Weekly API and consensus crude figures, typed in by the owner with
# `python -m run.enter_estimates`. Kept out of git, like the research store.
# change_mbbl is million barrels; entered_at is when it was typed (UTC) and is
# used as the publication time. Do not edit a line after a run has saved it.
estimates:
"""
_NUMBER = re.compile(r"^([+-]?\d+(?:\.\d+)?)m?$")


def default_week(now: datetime) -> date:
    """The last Friday that is already over in New York: the week API and EIA report next."""
    today = now.astimezone(EASTERN).date()
    days_back = (today.weekday() - 4) % 7 or 7
    return today - timedelta(days=days_back)


def parse_mbbl(text: str) -> float | None:
    """'-2.100M' -> -2.1. Blank -> None. Anything else raises ValueError."""
    cleaned = text.strip().lower().replace(" ", "").replace(",", "")
    if not cleaned:
        return None
    match = _NUMBER.match(cleaned)
    if match is None:
        raise ValueError(text)
    return float(match.group(1))


def main(
    argv: list[str] | None = None,
    *,
    path: Path | str = PATH,
    ask=input,
    say=print,
    now: datetime | None = None,
    open_page=webbrowser.open,
) -> int:
    parser = argparse.ArgumentParser(description="Type this week's API and consensus crude figures.")
    parser.add_argument("--only-if-missing", action="store_true",
                        help="Close at once, quietly, if this week's two figures are already typed.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the calendar pages.")
    args = parser.parse_args(argv)

    clock = now or datetime.now(timezone.utc)
    file = Path(path)
    plain_ask = ask

    def ask(question):  # drop the invisible byte-order mark some terminals send first
        return plain_ask(question).replace("﻿", "")

    week = default_week(clock)
    if args.only_if_missing and not _missing(file, week):
        return ALREADY_DONE

    if not args.no_browser:
        for url in PAGES.values():
            open_page(url)
    say("API usually posts Tuesday about 4:30 pm Eastern (Wednesday after a Monday holiday).")
    say("EIA posts Wednesday at 10:30 am Eastern; type the consensus before then.")

    week = _ask_week(ask, say, week)
    entries = []
    for figure in _missing(file, week):
        value = _ask_number(ask, say, f"{QUESTIONS[figure]} for week ending {week} (Enter to skip): ")
        if value is None:
            continue
        entry = {
            "week_ending": week.isoformat(),
            "figure": figure,
            "change_mbbl": value,
            "entered_at": clock.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_url": PAGES[figure],
        }
        try:
            build_record({**entry, "week_ending": week}, clock)
        except BadEntry as exc:
            say(f"Not saved, {entry_name(entry)}: {exc}")
            continue
        entries.append(entry)

    if entries:
        _append(file, entries)
        say(f"Saved {len(entries)} figure{'s' if len(entries) != 1 else ''} to {file}. "
            "The next `python -m run` picks them up.")
    else:
        say("Nothing new was typed.")
    return 0


def _missing(file: Path, week: date) -> list[str]:
    """The figures not yet typed for this week, in asking order."""
    typed = {
        entry.get("figure")
        for entry in read_entries(file)
        if isinstance(entry, dict) and str(entry.get("week_ending")) == week.isoformat()
    }
    return [figure for figure in FIGURES if figure not in typed]


def _ask_week(ask, say, suggested: date) -> date:
    while True:
        text = ask(f"Week ending (a Friday) [{suggested}]: ").strip()
        if not text:
            return suggested
        try:
            chosen = date.fromisoformat(text)
        except ValueError:
            say(f"{text!r} is not a date like {suggested}.")
            continue
        if chosen.weekday() != 4:
            say(f"{chosen} is not a Friday.")
            continue
        return chosen


def _ask_number(ask, say, question: str) -> float | None:
    while True:
        text = ask(question)
        try:
            return parse_mbbl(text)
        except ValueError:
            say(f"{text!r} is not a number like -2.1 or -2.100M.")


def _append(file: Path, entries: list[dict]) -> None:
    text = file.read_text(encoding="utf-8") if file.is_file() else HEADER
    if not text.endswith("\n"):
        text += "\n"
    for entry in entries:
        text += (
            f"  - {{week_ending: {entry['week_ending']}, figure: {entry['figure']}, "
            f"change_mbbl: {entry['change_mbbl']}, entered_at: \"{entry['entered_at']}\", "
            f"source_url: \"{entry['source_url']}\"}}\n"
        )
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
