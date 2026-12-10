"""Tests for run/ask_ray.py: questions for the owner to ask the Ask Ray chatbot.

Written before the code. A run raises a question only where the analysts
disagree about cause and effect, or a scored forecast missed for that reason.
"""
from datetime import datetime, timezone

import yaml

from run.ask_ray import (
    HEADING,
    MAX_PER_RUN,
    add_questions,
    format_block,
    manual_question,
    open_questions,
    questions_from_run,
    read_ledger,
    record_answer,
    redact_numbers,
)

ASKED = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)
QUESTION = "Will US commercial crude stocks (PET.WCESTUS1.W) draw in the week ending 2026-12-18?"


def message(payload_type, payload, sender="orchestrator"):
    return {"from_agent": sender, "payload_type": payload_type, "payload": payload}


def contract():
    return message("evidence_contract", {
        "question": QUESTION,
        "mechanism": {"chain": ["SPR barrels arrive late", "commercial stocks draw", "M1-M2 firms"]},
    }, "mechanism-crude")


def challenge(rival="Refiners cut runs by 400 kb/d, so demand fell faster than supply."):
    return message("challenge", {
        "step": 2,
        "view": "Stocks build.",
        "weaknesses": ["CL settled at $71.42, so the spread move was small", "imports may rise"],
        "would_settle": ["refinery runs", "imports"],
        "rival_explanation": rival,
    }, "challenger")


def decision(disagreement):
    body = {"decision": "monitor", "reasons": ["x"], "gate_1": "pass", "gate_2": "pass", "risk_gate": "not_run"}
    if disagreement is not None:
        body["disagreement_class"] = disagreement
    return message("decision", body)


def lesson(error_class):
    return message("lesson_card", {
        "lesson_id": "lc_1",
        "forecast_id": "fc_1",
        "outcome": "miss",
        "error_class": error_class,
        "concepts": ["spr_release"],
        "plain_language_lesson": "We expected a 3.2 million barrel draw, but exports jumped.",
        "mastery_question": "Why can an SPR release raise exports?",
    }, "evaluator")


def test_numbers_are_removed_but_dates_and_series_names_stay():
    text = "CL settled at $71.42 (M1-M2 0.35) on 2026-12-04; PET.WCESTUS1.W fell 3,386 kbbl, -2.1%."
    assert redact_numbers(text) == (
        "CL settled at [number] (M1-M2 [number]) on 2026-12-04; PET.WCESTUS1.W fell [number] kbbl, [number]."
    )


def test_a_mechanism_disagreement_raises_one_question():
    [q] = questions_from_run([contract(), challenge(), decision("mechanism")], question=QUESTION)
    assert q["trigger"] == "disagreement: mechanism"
    text = q["question"]
    assert "SPR barrels arrive late -> commercial stocks draw -> M1-M2 firms" in text
    assert "Refiners cut runs by [number] kb/d" in text
    # the first weakness, with its price removed
    assert "CL settled at [number], so the spread move was small" in text
    # licensed futures prices never leave the project
    assert "71.42" not in text and "400" not in text
    assert "not trading advice" in text
    assert q["id"].startswith("ray_")


def test_an_expectations_disagreement_also_raises_one():
    [q] = questions_from_run([contract(), challenge(), decision("expectations")], question=QUESTION)
    assert q["trigger"] == "disagreement: expectations"


def test_other_disagreements_raise_none():
    for kind in ("none", "facts", "horizon", "usefulness", None):
        assert questions_from_run([contract(), challenge(), decision(kind)], question=QUESTION) == []


def test_a_miss_for_a_mechanism_reason_raises_a_question():
    [q] = questions_from_run([lesson("mechanism")], question=QUESTION)
    assert q["trigger"] == "missed forecast: mechanism"
    assert "We expected a [number] million barrel draw, but exports jumped." in q["question"]
    assert "Why can an SPR release raise exports?" in q["question"]


def test_a_miss_for_a_data_reason_raises_none():
    assert questions_from_run([lesson("data"), lesson("timing")], question=QUESTION) == []


def test_at_most_two_questions_per_run():
    messages = [contract(), challenge(), decision("mechanism"), lesson("mechanism"),
                lesson("expectations"), lesson("counterforce")]
    assert len(questions_from_run(messages, question=QUESTION)) == MAX_PER_RUN == 2


def test_the_same_question_has_the_same_id():
    first = questions_from_run([contract(), challenge(), decision("mechanism")], question=QUESTION)
    again = questions_from_run([contract(), challenge(), decision("mechanism")], question=QUESTION)
    other = questions_from_run([contract(), challenge("Exports rose."), decision("mechanism")], question=QUESTION)
    assert first[0]["id"] == again[0]["id"] != other[0]["id"]


def test_questions_are_saved_once_and_listed_while_open(tmp_path):
    path = tmp_path / "ask_ray.yaml"
    raised = questions_from_run([contract(), challenge(), decision("mechanism")], question=QUESTION)
    assert len(add_questions(path, raised, asked_at=ASKED, run_id="run_x")) == 1
    assert add_questions(path, raised, asked_at=ASKED, run_id="run_y") == []
    [entry] = read_ledger(path)
    assert entry["status"] == "open"
    assert entry["asked_at"] == "2026-12-15T23:00:00Z"
    assert entry["run_id"] == "run_x"
    assert entry["answer"] is None
    assert [q["id"] for q in open_questions(path)] == [entry["id"]]


def test_an_answer_closes_the_question_and_keeps_the_text(tmp_path):
    path = tmp_path / "ask_ray.yaml"
    [q] = add_questions(path, [manual_question("Why does backwardation reward early pickup?")],
                        asked_at=ASKED, run_id="chat")
    record_answer(path, q["id"], "Prompt barrels are dearer than later ones...\n", answered_at=ASKED)
    [entry] = read_ledger(path)
    assert entry["status"] == "answered"
    assert entry["answer"] == "Prompt barrels are dearer than later ones..."
    assert entry["answered_at"] == "2026-12-15T23:00:00Z"
    assert open_questions(path) == []
    # the file stays plain YAML the owner can read
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["questions"][0]["id"] == q["id"]


def test_an_answer_to_an_unknown_question_is_refused(tmp_path):
    import pytest

    with pytest.raises(KeyError):
        record_answer(tmp_path / "ask_ray.yaml", "ray_missing", "text", answered_at=ASKED)


def test_a_manual_question_is_kept_as_written_apart_from_numbers():
    q = manual_question("When SPR deliveries run 4.3 million barrels behind, what usually explains it?")
    assert q["trigger"] == "manual"
    assert q["question"] == "When SPR deliveries run [number] million barrels behind, what usually explains it?"


def test_the_block_is_headed_for_the_owner_to_copy():
    q = manual_question("Why?")
    block = format_block([dict(q, id="ray_abc")])
    assert block.splitlines()[0] == HEADING == "Ask Ray Answer"
    assert "ray_abc" in block and "Why?" in block
    assert format_block([]) == ""


def test_git_ignores_the_ledger_because_the_repository_is_public():
    from pathlib import Path

    from run.ask_ray import PATH

    ignored = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8").split()
    assert PATH.relative_to(PATH.parents[1]).as_posix() == "store/ask_ray.yaml"
    assert "store/ask_ray.yaml" in ignored
