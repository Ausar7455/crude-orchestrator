"""Append-only SQLite store for evidence, events, and forecasts.

Rows are inserted and then left alone. The database itself rejects UPDATE and
DELETE, so a later bug cannot quietly rewrite history.

A revised stock figure is a new evidence record whose supersedes field names
the old record id. A corrected forecast is a new forecast id. An event status
change is a new snapshot: its history must start with the history already
stored and then add at least one entry. The earlier snapshot stays in the file.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from core.calcs import point_in_time

_CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


class StoreError(Exception):
    """The document was not stored. Nothing already in the file was changed."""


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((_CONTRACTS / name).read_text())
    return Draft202012Validator(schema, format_checker=FormatChecker())


_EVIDENCE = _validator("evidence_record.schema.json")
_EVENTS = _validator("event.schema.json")
_FORECASTS = _validator("forecast.schema.json")


class Store:
    """One research file. Use it as `with Store(path) as store`."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._ensure_schema()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def append_evidence(self, record: dict) -> None:
        self._require_object(record, "evidence")
        self._require_valid(record, _EVIDENCE, "evidence")
        self._insert(
            "INSERT INTO evidence (record_id, body) VALUES (?, ?)",
            (record["record_id"], _dump(record)),
            f"evidence {record['record_id']} is already stored",
        )

    def append_forecast(self, forecast: dict) -> None:
        self._require_object(forecast, "forecast")
        self._require_valid(forecast, _FORECASTS, "forecast")
        self._insert(
            "INSERT INTO forecasts (forecast_id, body) VALUES (?, ?)",
            (forecast["forecast_id"], _dump(forecast)),
            f"forecast {forecast['forecast_id']} is already logged",
        )

    def append_event(self, event: dict) -> None:
        """Store a new event, or a later snapshot that only adds history entries."""
        self._require_object(event, "event")
        self._require_valid(event, _EVENTS, "event")
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            previous = self._latest_event(event["event_id"])
            if previous is not None and not _history_extends(previous["history"], event["history"]):
                raise StoreError(
                    "event history must keep every earlier entry and add at least one"
                )
            self._conn.execute(
                "INSERT INTO events (event_id, body) VALUES (?, ?)",
                (event["event_id"], _dump(event)),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def evidence(self) -> list[dict]:
        """Every evidence record, oldest insert first."""
        return self._bodies("SELECT body FROM evidence ORDER BY rowid")

    def evidence_as_of(self, cutoff: datetime) -> list[dict]:
        """Evidence whose published_at is at or before the cutoff.

        The comparison is core.calcs.point_in_time, which uses published_at
        and never the observation date.
        """
        return point_in_time(self.evidence(), cutoff)

    def forecasts(self) -> list[dict]:
        """Every logged forecast, oldest insert first."""
        return self._bodies("SELECT body FROM forecasts ORDER BY rowid")

    def events(self) -> list[dict]:
        """Latest snapshot of each event, in the order the events were first stored."""
        return self._bodies(
            """
            SELECT e.body
            FROM events AS e
            JOIN (
                SELECT event_id, MIN(seq) AS first_seq, MAX(seq) AS latest_seq
                FROM events
                GROUP BY event_id
            ) AS grouped ON e.seq = grouped.latest_seq
            ORDER BY grouped.first_seq
            """
        )

    def event_snapshots(self, event_id: str) -> list[dict]:
        """Every stored snapshot of one event, oldest first."""
        return self._bodies(
            "SELECT body FROM events WHERE event_id = ? ORDER BY seq",
            (event_id,),
        )

    def _ensure_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS evidence (
                record_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS forecasts (
                forecast_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                body TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS evidence_no_update
            BEFORE UPDATE ON evidence
            BEGIN
                SELECT RAISE(ABORT, 'evidence is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS evidence_no_delete
            BEFORE DELETE ON evidence
            BEGIN
                SELECT RAISE(ABORT, 'evidence is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS forecasts_no_update
            BEFORE UPDATE ON forecasts
            BEGIN
                SELECT RAISE(ABORT, 'forecasts are append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS forecasts_no_delete
            BEFORE DELETE ON forecasts
            BEGIN
                SELECT RAISE(ABORT, 'forecasts are append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS events_no_update
            BEFORE UPDATE ON events
            BEGIN
                SELECT RAISE(ABORT, 'events are append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS events_no_delete
            BEFORE DELETE ON events
            BEGIN
                SELECT RAISE(ABORT, 'events are append-only');
            END;
            """
        )
        self._conn.commit()

    def _insert(self, sql: str, params: tuple, duplicate_message: str) -> None:
        try:
            self._conn.execute(sql, params)
            self._conn.commit()
        except sqlite3.IntegrityError:
            self._conn.rollback()
            raise StoreError(duplicate_message) from None

    def _latest_event(self, event_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT body FROM events WHERE event_id = ? ORDER BY seq DESC LIMIT 1",
            (event_id,),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def _bodies(self, sql: str, params: tuple = ()) -> list[dict]:
        rows = self._conn.execute(sql, params).fetchall()
        return [json.loads(row[0]) for row in rows]

    @staticmethod
    def _require_object(document: object, kind: str) -> None:
        if not isinstance(document, dict):
            raise StoreError(f"{kind} must be an object")

    @staticmethod
    def _require_valid(document: dict, validator: Draft202012Validator, kind: str) -> None:
        errors = sorted(validator.iter_errors(document), key=lambda item: list(item.path))
        if errors:
            raise StoreError(f"{kind} does not match its schema: {errors[0].message}")


def _dump(document: dict) -> str:
    return json.dumps(document, separators=(",", ":"), sort_keys=True)


def _history_extends(previous: list, proposed: object) -> bool:
    if not isinstance(proposed, list) or len(proposed) <= len(previous):
        return False
    return proposed[: len(previous)] == previous
