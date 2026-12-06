"""Deterministic gates the weekly run applies before a forecast can be logged.

Language models may argue for a forecast. These checks can stop it.
"""
from __future__ import annotations


def citation_problems(contract: dict, records: list[dict]) -> list[str]:
    """Reasons a contract's facts are not usable at this cutoff.

    Every cited record id must be in `records` (the evidence already public
    at the cutoff). A cited record flagged unverified_source is not usable.
    An empty list means this gate passed.
    """
    known = {record["record_id"]: record for record in records}
    problems: list[str] = []
    facts = contract.get("facts") or []
    if not facts:
        problems.append("contract has no facts")
    for fact in facts:
        record_ids = fact.get("records") or []
        if not record_ids:
            problems.append("a fact has no record ids")
        for record_id in record_ids:
            record = known.get(record_id)
            if record is None:
                problems.append(
                    f"cited record {record_id} is not in the evidence available at the cutoff"
                )
                continue
            if "unverified_source" in record.get("quality_flags", []):
                problems.append(f"cited record {record_id} is flagged unverified_source")
    return problems


def has_expectations_gap(note: dict) -> bool:
    """True when the expectations note states a non-empty one-sentence gap."""
    gap = note.get("gap")
    return isinstance(gap, str) and bool(gap.strip())


def decision_without_gap(model_decision: str) -> str:
    """The decision to use when the expectations note has no gap (gate 2 failed).

    Without a gap there is nothing the market has missed, so a forecast is not
    ready: ready_for_paper_evaluation becomes monitor. A stricter decision
    (insufficient_evidence, rejected) is kept as it is; a missing gap can only
    make a decision stricter, never softer.
    """
    if model_decision == "ready_for_paper_evaluation":
        return "monitor"
    return model_decision
