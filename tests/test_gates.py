"""Tests for the deterministic gates. Written before the weekly run used them."""
from core.gates import citation_problems, has_expectations_gap


def _record(record_id="ev_stocks", flags=None):
    return {"record_id": record_id, "quality_flags": flags or ["ok"]}


def test_known_clean_citation_passes():
    contract = {"facts": [{"text": "stocks", "records": ["ev_stocks"]}]}
    assert citation_problems(contract, [_record()]) == []


def test_unknown_citation_fails():
    contract = {"facts": [{"text": "stocks", "records": ["ev_missing"]}]}
    problems = citation_problems(contract, [_record()])
    assert problems == [
        "cited record ev_missing is not in the evidence available at the cutoff"
    ]


def test_unverified_source_fails():
    contract = {"facts": [{"text": "stocks", "records": ["ev_stocks"]}]}
    problems = citation_problems(contract, [_record(flags=["unverified_source"])])
    assert problems == ["cited record ev_stocks is flagged unverified_source"]


def test_expectations_gap_must_be_a_real_sentence():
    assert has_expectations_gap({"gap": "Stocks are high versus the curve."})
    assert not has_expectations_gap({"gap": "   "})
    assert not has_expectations_gap({})
