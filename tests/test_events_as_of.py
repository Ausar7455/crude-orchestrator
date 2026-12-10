"""Tests for core.calcs.events_as_of: the event ledger as it stood at a cutoff."""
from datetime import datetime, timezone

import pytest

from core.calcs import events_as_of


def event():
    return {
        "event_id": "evt_2026_101",
        "title": "DOE emergency sale",
        "instrument": "spr_release",
        "status": "effective",
        "disruption_type": "none",
        "primary_sources": ["ev_DOE_SPR_2026_101"],
        "history": [
            {"at": "2026-11-15T20:00:00Z", "status": "enacted", "source_record": "ev_DOE_SPR_2026_101"},
            {"at": "2026-12-01T14:00:00Z", "status": "effective", "source_record": "ev_DOE_SPR_2026_101"},
        ],
    }


def at(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def test_after_every_entry_the_event_is_unchanged():
    assert events_as_of([event()], at("2026-12-10T00:00:00Z")) == [event()]


def test_between_entries_later_history_is_cut_and_the_status_rolls_back():
    [seen] = events_as_of([event()], at("2026-11-20T00:00:00Z"))
    assert seen["status"] == "enacted"
    assert [h["status"] for h in seen["history"]] == ["enacted"]


def test_before_the_first_entry_the_event_is_not_shown():
    assert events_as_of([event()], at("2026-11-15T19:59:59Z")) == []


def test_an_entry_exactly_at_the_cutoff_counts():
    [seen] = events_as_of([event()], at("2026-12-01T14:00:00Z"))
    assert seen["status"] == "effective"


def test_the_input_is_not_changed():
    original = event()
    events_as_of([original], at("2026-11-20T00:00:00Z"))
    assert original == event()


def test_the_cutoff_needs_a_timezone():
    with pytest.raises(ValueError):
        events_as_of([event()], datetime(2026, 12, 1))
