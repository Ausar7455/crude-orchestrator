"""Tests for the append-only research store. Written before the store."""
import sqlite3
from datetime import datetime, timezone

import pytest

from store import Store, StoreError


def evidence(**overrides):
    record = {
        "record_id": "ev_stocks",
        "source": "EIA",
        "series_id": "PET.WCESTUS1.W",
        "observation_type": "stock",
        "value": 419800,
        "unit": "thousand barrels",
        "observation_period": {"start": "2026-11-27", "end": "2026-11-27"},
        "published_at": "2026-12-02T15:30:00Z",
        "retrieved_at": "2026-12-03T16:00:00Z",
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    record.update(overrides)
    return record


def forecast(**overrides):
    record = {
        "forecast_id": "fc_draw",
        "logged_at": "2026-12-05T22:00:00Z",
        "as_of": "2026-12-05T21:00:00Z",
        "statement": "US crude stocks are lower next week",
        "event_definition": {
            "series_id": "PET.WCESTUS1.W",
            "operator": "<",
            "threshold": 419800,
            "unit": "thousand barrels",
        },
        "probability": 0.62,
        "resolves_on": "2026-12-12",
        "resolution_source": "EIA",
        "status": "open",
        "track": "swing",
        "horizon_days": 7,
    }
    record.update(overrides)
    return record


def event(**overrides):
    record = {
        "event_id": "evt_2026_001",
        "title": "Talk of an export ban",
        "instrument": "ban",
        "status": "rumored",
        "disruption_type": "unknown",
        "primary_sources": [],
        "history": [
            {"at": "2026-12-01T15:00:00Z", "status": "rumored", "source_record": "ev_note"}
        ],
    }
    record.update(overrides)
    return record


def test_evidence_round_trips_and_a_later_revision_does_not_change_it(tmp_path):
    original = evidence()
    revision = evidence(
        record_id="ev_stocks_revision_1",
        vintage="revision_1",
        supersedes="ev_stocks",
        value=419000,
        quality_flags=["revised"],
    )
    with Store(tmp_path / "research.db") as store:
        store.append_evidence(original)
        store.append_evidence(revision)
        stored = store.evidence()
    assert stored[0] == original
    assert stored[1]["supersedes"] == "ev_stocks"
    assert stored[1]["value"] == 419000


def test_duplicate_evidence_id_is_rejected_and_the_original_stays(tmp_path):
    with Store(tmp_path / "research.db") as store:
        store.append_evidence(evidence())
        with pytest.raises(StoreError):
            store.append_evidence(evidence(value=1))
        assert store.evidence() == [evidence()]


def test_invalid_evidence_is_not_stored(tmp_path):
    bad = evidence()
    del bad["source"]
    with Store(tmp_path / "research.db") as store:
        with pytest.raises(StoreError):
            store.append_evidence(bad)
        assert store.evidence() == []


def test_evidence_as_of_keeps_only_records_already_published(tmp_path):
    later = evidence(record_id="ev_later", published_at="2026-12-10T15:30:00Z")
    with Store(tmp_path / "research.db") as store:
        store.append_evidence(evidence())
        store.append_evidence(later)
        cutoff = datetime(2026, 12, 3, tzinfo=timezone.utc)
        kept = [record["record_id"] for record in store.evidence_as_of(cutoff)]
        assert kept == ["ev_stocks"]
        with pytest.raises(ValueError):
            store.evidence_as_of(datetime(2026, 12, 3))


def test_forecast_is_kept_and_the_same_id_cannot_be_rewritten(tmp_path):
    original = forecast()
    rewritten = forecast(status="resolved_true", probability=0.99)
    with Store(tmp_path / "research.db") as store:
        store.append_forecast(original)
        with pytest.raises(StoreError):
            store.append_forecast(rewritten)
        assert store.forecasts() == [original]


def test_forecast_outside_its_track_is_not_stored(tmp_path):
    with Store(tmp_path / "research.db") as store:
        with pytest.raises(StoreError):
            store.append_forecast(forecast(horizon_days=30))
        assert store.forecasts() == []


def test_event_status_change_is_a_new_snapshot(tmp_path):
    original = event()
    changed = event(
        status="proposed",
        primary_sources=["ev_note"],
        history=original["history"] + [
            {"at": "2026-12-02T15:00:00Z", "status": "proposed", "source_record": "ev_note"}
        ],
    )
    with Store(tmp_path / "research.db") as store:
        store.append_event(original)
        store.append_event(changed)
        assert store.events() == [changed]
        assert store.event_snapshots("evt_2026_001") == [original, changed]


def test_event_history_cannot_be_rewritten_or_shortened(tmp_path):
    original = event()
    rewritten = event(
        status="enacted",
        primary_sources=["ev_note"],
        history=[
            {"at": "2026-12-01T15:00:00Z", "status": "enacted", "source_record": "ev_note"},
            {"at": "2026-12-02T15:00:00Z", "status": "enacted", "source_record": "ev_note"},
        ],
    )
    shortened = event(history=[])
    with Store(tmp_path / "research.db") as store:
        store.append_event(original)
        with pytest.raises(StoreError):
            store.append_event(rewritten)
        with pytest.raises(StoreError):
            store.append_event(shortened)
        assert store.events() == [original]
        assert store.event_snapshots("evt_2026_001") == [original]


def test_enacted_event_needs_a_source(tmp_path):
    with Store(tmp_path / "research.db") as store:
        with pytest.raises(StoreError):
            store.append_event(event(status="enacted"))
        assert store.events() == []


def test_database_rejects_update_and_delete(tmp_path):
    path = tmp_path / "research.db"
    with Store(path) as store:
        store.append_evidence(evidence())
        store.append_forecast(forecast())
        store.append_event(event())

    connection = sqlite3.connect(path)
    try:
        for table in ("evidence", "forecasts", "events"):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(f"UPDATE {table} SET body = '{{}}'")
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(f"DELETE FROM {table}")
    finally:
        connection.close()


def test_reopening_the_file_keeps_what_was_stored(tmp_path):
    path = tmp_path / "nested" / "research.db"
    with Store(path) as store:
        store.append_evidence(evidence())
    with Store(path) as store:
        assert store.evidence() == [evidence()]
