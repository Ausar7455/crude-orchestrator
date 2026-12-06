"""The schemas for agent replies that had none: task, expectations note, challenge, decision."""
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

CONTRACTS = Path(__file__).parents[1] / "contracts"


def check(name):
    schema = json.loads((CONTRACTS / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


NOTE = {"priced_in": "A small draw.", "would_surprise": "A build.", "gap": "Stocks are high.", "limits": "COT is Tuesday."}


def test_a_full_expectations_note_is_valid():
    assert check("expectations_note.schema.json").is_valid(NOTE)


@pytest.mark.parametrize("gap", ["", None])
def test_no_gap_is_a_valid_answer(gap):
    # "No gap" is a real result. Gate 2 then makes the decision monitor.
    assert check("expectations_note.schema.json").is_valid({**NOTE, "gap": gap})


def test_a_note_without_the_gap_field_is_invalid():
    note = {key: value for key, value in NOTE.items() if key != "gap"}
    note["surprise_gap"] = "Stocks are high."
    assert not check("expectations_note.schema.json").is_valid(note)


def test_a_blind_challenge_needs_only_a_view():
    assert check("challenge.schema.json").is_valid({"step": 1, "view": "Stocks stay high."})


def test_an_informed_challenge_needs_weaknesses_and_what_would_settle_them():
    validator = check("challenge.schema.json")
    assert not validator.is_valid({"step": 2, "view": "Stocks stay high."})
    assert validator.is_valid(
        {"step": 2, "view": "Stocks stay high.", "weaknesses": ["exports"], "would_settle": ["export series"]}
    )


def test_a_decision_needs_a_known_decision_and_a_reason():
    validator = check("orchestrator_decision.schema.json")
    assert validator.is_valid({"decision": "monitor", "reasons": ["No gap."]})
    assert not validator.is_valid({"decision": "monitor", "reasons": []})
    assert not validator.is_valid({"decision": "buy", "reasons": ["No gap."]})
    assert not validator.is_valid({"status": "monitor", "rationale": "No gap."})


def test_a_task_needs_a_track_a_horizon_and_a_stopping_rule():
    validator = check("task.schema.json")
    good = {"question": "Draw?", "track": "swing", "horizon_days": 7, "stopping_rule": "Stop if records are missing."}
    assert validator.is_valid(good)
    assert not validator.is_valid({**good, "track": "weekly"})
    assert not validator.is_valid({key: value for key, value in good.items() if key != "stopping_rule"})
