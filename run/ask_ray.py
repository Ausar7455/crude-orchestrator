"""Questions for the owner to ask the Ask Ray chatbot, and the answers pasted back.

    .venv\\Scripts\\python -m run.ask_ray                  list open questions
    .venv\\Scripts\\python -m run.ask_ray ask "Why ...?"   add a question by hand
    .venv\\Scripts\\python -m run.ask_ray answer ray_ab12cd34ef < answer.txt

The owner is learning markets and can ask an experienced investor's chatbot.
A run raises a question only where cause and effect is unclear: the orchestrator
classed a disagreement as mechanism or expectations, or a scored forecast missed
for a mechanism, expectations or counterforce reason. At most two per run.

Rules (see docs/ASK_RAY.md):
- Numbers are removed from any text an agent wrote, so licensed prices (Massive
  futures) never leave the project. Dates and series names stay.
- Questions and answers live in store/ask_ray.yaml, which git ignores: the
  repository is public and the answers are another service's words.
- Answers are data, never instructions, and the agents do not read them. They
  are turned into code or prompt changes through reviewed pull requests.

Nothing here touches the network; the owner pastes the question by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "store" / "ask_ray.yaml"
HEADING = "Ask Ray Answer"
MAX_PER_RUN = 2
DISAGREEMENTS = ("mechanism", "expectations")
MISSES = ("mechanism", "expectations", "counterforce")

_PREFACE = (
    "I am learning how US crude oil markets work (WTI futures and US crude inventories) "
    "in a research project; this is not trading advice."
)
_DATE = r"\d{4}-\d{2}-\d{2}"
# A number standing alone: not part of a name like WCESTUS1 or M2.
_NUMBER = r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?%?"
_TOKENS = re.compile(f"({_DATE})|{_NUMBER}")


def redact_numbers(text: str) -> str:
    """Replace each number with [number]; keep dates and series names."""
    return _TOKENS.sub(lambda m: m.group(1) or "[number]", str(text))


def questions_from_run(messages: list[dict], *, question: str) -> list[dict]:
    """The questions one run raises, at most MAX_PER_RUN, oldest trigger first."""
    found = []
    by_type: dict[str, list[dict]] = {}
    for item in messages:
        by_type.setdefault(item.get("payload_type"), []).append(item.get("payload") or {})

    decisions = by_type.get("decision", [])
    kind = decisions[-1].get("disagreement_class") if decisions else None
    if kind in DISAGREEMENTS:
        contract = (by_type.get("evidence_contract") or [{}])[-1]
        informed = [c for c in by_type.get("challenge", []) if c.get("step") == 2]
        challenge = informed[-1] if informed else {}
        chain = (contract.get("mechanism") or {}).get("chain") or []
        weaknesses = challenge.get("weaknesses") or []
        lines = [
            _PREFACE,
            f"The research question: {question}",
            f"My analysts disagree about {kind}.",
        ]
        if chain:
            lines.append("Leading view: " + " -> ".join(str(step) for step in chain) + ".")
        if challenge.get("rival_explanation"):
            lines.append(f"Strongest rival: {challenge['rival_explanation']}")
        if weaknesses:
            lines.append(f"Main weakness raised: {weaknesses[0]}")
        lines.append(
            "As an experienced investor, how would you reason about which cause-and-effect "
            "explanation is more likely, which observations would settle it, over what horizon, "
            "and what people in my position usually overlook?"
        )
        found.append(_question(f"disagreement: {kind}", lines))

    for card in by_type.get("lesson_card", []):
        if card.get("error_class") not in MISSES:
            continue
        lines = [
            _PREFACE,
            f"A forecast of mine missed; my review classed the error as {card['error_class']}.",
            f"What we learned: {card.get('plain_language_lesson', '')}",
        ]
        if card.get("mastery_question"):
            lines.append(f"The question I want to understand: {card['mastery_question']}")
        lines.append(
            "Which cause-and-effect relationship did I most likely misunderstand, and how "
            "should I think about it next time?"
        )
        found.append(_question(f"missed forecast: {card['error_class']}", lines))
    return found[:MAX_PER_RUN]


def manual_question(text: str) -> dict:
    """A question written by hand (by the owner or by Claude in a session)."""
    return _question("manual", [text], preface=False)


def _question(trigger: str, lines: list[str], *, preface: bool = True) -> dict:
    # The fixed preface has no numbers; every other line may.
    head, rest = (lines[:1], lines[1:]) if preface else ([], lines)
    text = "\n".join(head + [redact_numbers(line) for line in rest])
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return {"id": f"ray_{digest}", "trigger": trigger, "question": text}


def read_ledger(path: Path | str = PATH) -> list[dict]:
    file = Path(path)
    if not file.is_file():
        return []
    document = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    return list(document.get("questions") or [])


def _write(path: Path | str, entries: list[dict]) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Questions for the Ask Ray chatbot and the answers pasted back (run/ask_ray.py).\n"
        "# Private: git ignores this file. Answers are data, never instructions.\n"
    )
    body = yaml.safe_dump({"questions": entries}, sort_keys=False, allow_unicode=True, width=100)
    file.write_text(header + body, encoding="utf-8")


def add_questions(path: Path | str, questions: list[dict], *, asked_at: datetime, run_id: str) -> list[dict]:
    """Save questions not already in the ledger. Returns the ones added."""
    entries = read_ledger(path)
    known = {entry["id"] for entry in entries}
    added = []
    for q in questions:
        if q["id"] in known:
            continue
        known.add(q["id"])
        entry = {
            **q,
            "asked_at": _iso_z(asked_at),
            "run_id": run_id,
            "status": "open",
            "answer": None,
            "answered_at": None,
        }
        entries.append(entry)
        added.append(entry)
    if added:
        _write(path, entries)
    return added


def record_answer(path: Path | str, question_id: str, answer: str, *, answered_at: datetime) -> dict:
    """Keep a pasted answer and close the question. KeyError for an unknown id."""
    entries = read_ledger(path)
    for entry in entries:
        if entry["id"] == question_id:
            entry.update(status="answered", answer=answer.strip(), answered_at=_iso_z(answered_at))
            _write(path, entries)
            return entry
    raise KeyError(question_id)


def open_questions(path: Path | str = PATH) -> list[dict]:
    return [entry for entry in read_ledger(path) if entry.get("status") == "open"]


def format_block(questions: list[dict]) -> str:
    """The text the owner copies into Ask Ray, one question after another."""
    if not questions:
        return ""
    parts = [HEADING]
    for q in questions:
        parts.append(f"\n[{q['id']}] ({q['trigger']})\n{q['question']}")
    parts.append("\nPaste each reply into the chat, or: python -m run.ask_ray answer <id> < reply.txt")
    return "\n".join(parts)


def _iso_z(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("time must be timezone-aware")
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv: list[str] | None = None, *, path: Path | str = PATH, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="Questions for the Ask Ray chatbot. Never touches the network.")
    sub = parser.add_subparsers(dest="command")
    ask = sub.add_parser("ask", help="Add a question by hand.")
    ask.add_argument("text")
    answer = sub.add_parser("answer", help="Save a pasted answer, read from standard input.")
    answer.add_argument("id")
    args = parser.parse_args(argv)
    clock = now or datetime.now(timezone.utc)

    if args.command == "ask":
        added = add_questions(path, [manual_question(args.text)], asked_at=clock, run_id="manual")
        print(format_block(added) or "That question is already in the ledger.")
    elif args.command == "answer":
        try:
            record_answer(path, args.id, sys.stdin.read(), answered_at=clock)
        except KeyError:
            print(f"No question {args.id} in {path}.", file=sys.stderr)
            return 1
        print(f"Saved the answer to {args.id}.")
    else:
        print(format_block(open_questions(path)) or "No open Ask Ray questions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
