"""One swing research run from the command line.

`python -m run` reads keys from .env, fetches the last four weeks of the EIA
weekly crude balance (stocks, production, imports, exports, refinery runs), the
last ten trading days of WTI and Brent spot prices, and the latest CFTC crude
positions, the daily NYMEX CL settlements of the front contracts (Massive), the active DOE SPR sale and exchange postings from
www.spr.doe.gov, plus any SPR notices the owner typed into
config/spr_notices.yaml and the weekly API and consensus figures typed into
store/weekly_estimates.yaml (by `python -m run.enter_estimates`), saves them, and asks the weekly runner for a
decision.
`--dry-run` still fetches and saves, and it does not call a model.

This command never places an order.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.cost import estimate_run_cost_usd
from run.ask_ray import add_questions, format_block, questions_from_run
from run.weekly import MODELS, default_client, weekly_run
from store import Store, StoreError
from steward.cftc import CftcError, fetch_crude_oil_cot
from steward.eia import EiaError, fetch_eia_evidence
from steward.futures import fetch_cl_settlements
from steward.result import StewardResult
from steward.spr_notices import load_spr_notices
from steward.spr_postings import fetch_spr_postings
from steward.weekly_estimates import load_weekly_estimates

fetch_eia = fetch_eia_evidence
fetch_cftc = fetch_crude_oil_cot
default_fetch_spr = fetch_spr_postings
default_fetch_futures = fetch_cl_settlements

ROOT = Path(__file__).resolve().parents[1]
# Typed in each week by `python -m run.enter_estimates`; kept out of git like the store.
ESTIMATES_PATH = ROOT / "store" / "weekly_estimates.yaml"
QUESTION = (
    "Will US commercial crude stocks (EIA weekly series PET.WCESTUS1.W, which excludes the SPR) "
    "draw over the next 2 to 10 days?"
)


def load_env_file(path: Path | str, environ: dict[str, str]) -> None:
    """Copy KEY=VALUE lines into `environ` without replacing keys already set.

    A missing file is fine: the keys may already be in the environment.
    Values are not printed.
    """
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in environ:
            environ[key] = value


def swing_models() -> list[str]:
    """The six model calls a full swing run makes when evidence is public.

    Nothing is due to score on this command, so the evaluator does not add a call.
    The order is the order in the weekly runner: orchestrator, mechanism,
    expectations, challenger twice, then the orchestrator again.
    """
    return [
        MODELS["orchestrator"],
        MODELS["mechanism-crude"],
        MODELS["expectations"],
        MODELS["challenger"],
        MODELS["challenger"],
        MODELS["orchestrator"],
    ]


def main(
    argv: list[str] | None = None,
    *,
    env_path: Path | str | None = None,
    environ: dict[str, str] | None = None,
    fetch_eia=fetch_eia,
    fetch_cftc=fetch_cftc,
    run_week=weekly_run,
    client_factory=default_client,
    now: datetime | None = None,
    spr_notices_path: Path | str | None = None,
    fetch_spr=None,
    estimates_path: Path | str | None = None,
    fetch_futures=None,
) -> int:
    """Fetch, save, and (unless --dry-run) judge one swing week. Returns a process code."""
    parser = argparse.ArgumentParser(
        description="Run one swing research pass. It saves evidence and may call a model. It never places an order."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Save the latest evidence and skip every model call.",
    )
    parser.add_argument(
        "--store",
        default=str(ROOT / "store" / "research.db"),
        help="SQLite file for evidence and forecasts.",
    )
    parser.add_argument("--question", default=QUESTION, help="The swing question the agents are asked.")
    args = parser.parse_args(argv)

    clock = now or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        print("The clock must include a timezone.", file=sys.stderr)
        return 1

    values = os.environ if environ is None else environ
    load_env_file(ROOT / ".env" if env_path is None else env_path, values)
    api_key = values.get("EIA_API_KEY", "").strip()
    if not api_key:
        print("EIA_API_KEY is missing. Add it to .env.", file=sys.stderr)
        return 1
    token = values.get("CFTC_APP_TOKEN", "").strip() or None
    massive_key = values.get("MASSIVE_API_KEY", "").strip()

    try:
        eia = fetch_eia(api_key=api_key, retrieved_at=clock)
        cftc = fetch_cftc(retrieved_at=clock, app_token=token)
    except (EiaError, CftcError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    problems = _fetch_problems("EIA", eia) + _fetch_problems("CFTC", cftc)
    notices = load_spr_notices(
        ROOT / "config" / "spr_notices.yaml" if spr_notices_path is None else spr_notices_path,
        retrieved_at=clock,
    )
    problems += [f"SPR notices rejected {row['notice']}: {row['reason']}" for row in notices.rejected]
    estimates = load_weekly_estimates(
        ESTIMATES_PATH if estimates_path is None else estimates_path,
        retrieved_at=clock,
    )
    problems += [f"Weekly estimates rejected {row['entry']}: {row['reason']}" for row in estimates.rejected]
    # DOE problems are warnings: a missing SPR posting must not block the EIA run.
    spr = (fetch_spr or default_fetch_spr)(retrieved_at=clock)
    for line in spr.warnings:
        print(f"SPR postings: {line}", file=sys.stderr)
    # Futures problems are warnings too: the EIA run goes on without a curve.
    futures = _fetch_futures(fetch_futures or default_fetch_futures, massive_key, clock)
    with Store(args.store) as store:
        saved, already = _save_new(store, [*eia.records, *cftc.records, *spr.records, *futures.records])
        problems += _save_notices(store, notices)
        problems += _save_typed(store, estimates.records)
        _save_postings(store, spr.events)
        if problems:
            for line in problems:
                print(line, file=sys.stderr)
            return 1
        if args.dry_run:
            print(_summary(
                decision="not run",
                reasons=["Dry run: evidence was saved and no model was called."],
                cost=estimate_run_cost_usd([]),
                saved=saved,
                already=already,
            ))
            return 0

        public = store.evidence_as_of(clock)
        client = None
        if public:
            try:
                client = client_factory()
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return 1
        # Replies the run refuses are kept beside the store, for reading later.
        rejected_path = Path(args.store).parent / "rejected_replies.jsonl"
        result = run_week(
            store=store,
            as_of=clock,
            client=client,
            run_id=_run_id(clock),
            now=clock,
            question=args.question,
            track="swing",
            rejected_path=rejected_path,
        )
        cost = estimate_run_cost_usd(swing_models() if public else [])
        print(_summary(
            decision=result.decision,
            reasons=_reasons(result),
            cost=cost,
            saved=saved,
            already=already,
        ))
        if result.rejected_replies:
            count = result.rejected_replies
            noun = "reply was" if count == 1 else "replies were"
            print(f"{count} rejected model {noun} saved to {rejected_path}")
        # Cause-and-effect questions for the owner to put to the Ask Ray chatbot.
        raised = questions_from_run(result.messages, question=args.question)
        added = add_questions(Path(args.store).parent / "ask_ray.yaml", raised, asked_at=clock, run_id=result.run_id)
        if added:
            print()
            print(format_block(added))
    return 0


def _fetch_futures(fetch, api_key: str, clock: datetime) -> StewardResult:
    """CL settlements from Massive, with every problem printed as a warning."""
    if not api_key:
        print("MASSIVE_API_KEY is missing; futures settlements were skipped. Add it to .env.", file=sys.stderr)
        return StewardResult()
    result = fetch(api_key=api_key, retrieved_at=clock)
    for line in result.open_issues:
        print(f"Futures: {line}", file=sys.stderr)
    for row in result.rejected:
        print(f"Futures rejected {row.get('period')}: {row.get('reason')}", file=sys.stderr)
    return result


def _fetch_problems(source: str, result) -> list[str]:
    """Explain an empty download, a rejected row, or an open issue. Empty means none."""
    lines = []
    if not result.records:
        lines.append(f"{source} returned no records.")
    for issue in result.open_issues:
        lines.append(f"{source}: {issue}")
    for row in result.rejected:
        if isinstance(row, dict):
            period = row.get("period")
            reason = row.get("reason") or "row was rejected"
        else:
            period = None
            reason = str(row)
        if period:
            lines.append(f"{source} rejected {period}: {reason}")
        else:
            lines.append(f"{source} rejected a row: {reason}")
    return lines


def _save_new(store, records: list[dict]) -> tuple[int, int]:
    saved = 0
    already = 0
    for record in records:
        try:
            store.append_evidence(record)
        except StoreError as exc:
            if "already stored" not in str(exc):
                raise
            already += 1
        else:
            saved += 1
    return saved, already


def _save_notices(store, notices) -> list[str]:
    """Save new SPR notices and new status entries. Returns problems; empty means none.

    A notice already saved is skipped when unchanged. One whose saved fields
    were edited is reported and left as it was: records are append-only.
    """
    problems = []
    stored = {record["record_id"]: record for record in store.evidence()}
    for record, event in zip(notices.records, notices.events):
        old = stored.get(record["record_id"])
        if old is not None and _without_retrieved(old) != _without_retrieved(record):
            problems.append(
                f"SPR notice {event['event_id']} changed after it was saved; "
                "add a new notice with a new event_id instead"
            )
            continue
        if old is None:
            store.append_evidence(record)
        snapshots = store.event_snapshots(event["event_id"])
        if snapshots and snapshots[-1] == event:
            continue
        try:
            store.append_event(event)
        except StoreError:
            problems.append(
                f"SPR notice {event['event_id']} changed after it was saved; "
                "only new history entries can be added"
            )
    return problems


def _save_typed(store, records: list[dict]) -> list[str]:
    """Save new typed-in weekly estimates. Returns problems; empty means none.

    An estimate already saved is skipped when unchanged. One whose saved value
    was edited is reported and left as it was: records are append-only.
    """
    problems = []
    stored = {record["record_id"]: record for record in store.evidence()}
    for record in records:
        old = stored.get(record["record_id"])
        if old is None:
            store.append_evidence(record)
        elif _without_retrieved(old) != _without_retrieved(record):
            week = record["observation_period"]["end"]
            figure = "api" if record["source"] == "API" else "consensus"
            problems.append(
                f"Weekly estimate {week} {figure} changed after it was saved; "
                "a saved figure stays as it was"
            )
    return problems


def _save_postings(store, events: list[dict]) -> None:
    """Save fetched SPR events, keeping each one's history append-only.

    A fetched event carries one history entry dated this run. It is saved when
    new; after that, a snapshot is added only when the status changes, a new
    record backs it, or its release terms change, by adding this run's entry to
    the stored history.
    """
    for event in events:
        snapshots = store.event_snapshots(event["event_id"])
        if not snapshots:
            store.append_event(event)
            continue
        stored = snapshots[-1]
        new_sources = [s for s in event["primary_sources"] if s not in stored["primary_sources"]]
        same_terms = event.get("spr_terms") == stored.get("spr_terms")
        if event["status"] == stored["status"] and not new_sources and same_terms:
            continue
        store.append_event({
            **event,
            "primary_sources": stored["primary_sources"] + new_sources,
            "history": stored["history"] + event["history"][-1:],
        })


def _without_retrieved(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "retrieved_at"}


def _reasons(result) -> list[str]:
    for message in reversed(result.messages):
        if message.get("payload_type") == "decision":
            reasons = message.get("payload", {}).get("reasons") or []
            return [reason for reason in reasons if isinstance(reason, str)]
    return []


def _summary(*, decision: str, reasons: list[str], cost, saved: int, already: int) -> str:
    lines = [
        f"Decision: {decision}",
        "Reasons:",
    ]
    if reasons:
        lines.extend(f"- {reason}" for reason in reasons)
    else:
        lines.append("- No reasons were recorded.")
    lines.append(f"Estimated model cost: ${cost}")
    lines.append(_saved_line(saved, already))
    return "\n".join(lines)


def _saved_line(saved: int, already: int) -> str:
    line = f"Saved {saved} evidence {_noun(saved)}."
    if already:
        verb = "was" if already == 1 else "were"
        line += f" {already} evidence {_noun(already)} {verb} already in the store."
    return line


def _noun(count: int) -> str:
    return "record" if count == 1 else "records"


def _run_id(clock: datetime) -> str:
    stamp = clock.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{stamp}"
