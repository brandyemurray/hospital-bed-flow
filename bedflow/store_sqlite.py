"""SQLite store for the API and demo, with the same contract as MemoryStore.

The Firestore implementation in Google Cloud does the same thing with a transaction per event:
read the bed documents, compare versions, write. Here a single SQL transaction with
`UPDATE ... WHERE version < :seq` gives the same compare-and-set.
"""
from __future__ import annotations

import json
import sqlite3
import time

from .core import Event, new_states
from .network import Bed

SCHEMA = """
CREATE TABLE IF NOT EXISTS beds (
  bed_id TEXT PRIMARY KEY, hospital_id TEXT, unit_id TEXT, unit_type TEXT, unit_specialty TEXT,
  room_id TEXT, room_type TEXT, negative_pressure INT, telemetry INT,
  status TEXT, encounter_id TEXT, patient_token TEXT, attributes TEXT,
  version INT, updated_at REAL, held_until REAL);
CREATE INDEX IF NOT EXISTS beds_h ON beds(hospital_id);
CREATE TABLE IF NOT EXISTS applied_events (event_id TEXT PRIMARY KEY, applied_at REAL);
CREATE TABLE IF NOT EXISTS bed_history (bed_id TEXT, event_id TEXT, source_seq INT, event_type TEXT,
  outcome TEXT, at REAL);
CREATE TABLE IF NOT EXISTS hospital_freshness (hospital_id TEXT PRIMARY KEY, last_event_at REAL,
  last_published_at REAL);
CREATE TABLE IF NOT EXISTS bed_requests (encounter_id TEXT PRIMARY KEY, hospital_id TEXT, attributes TEXT,
  age_band TEXT, waiting_since REAL, status TEXT);
CREATE TABLE IF NOT EXISTS predictions (prediction_id TEXT PRIMARY KEY, encounter_id TEXT, model_version TEXT,
  predicted_days REAL, p10_days REAL, p90_days REAL, scored_at REAL);
CREATE TABLE IF NOT EXISTS proposals (proposal_id TEXT PRIMARY KEY, encounter_id TEXT, hospital_id TEXT,
  status TEXT, created_at REAL, body TEXT, decided_by TEXT, decided_at REAL, decision_note TEXT);
"""


class SqliteStore:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    # setup --------------------------------------------------------------------------------------
    def load_beds(self, beds: list[Bed], census: dict[str, tuple]) -> None:
        rows = []
        for b in beds:
            status, enc, tok, attrs = census.get(b.bed_id, ("READY", None, None, {}))
            rows.append((b.bed_id, b.hospital_id, b.unit_id, b.unit_type, b.unit_specialty, b.room_id, b.room_type,
                         int(b.negative_pressure), int(b.telemetry), status, enc, tok, json.dumps(attrs), 0,
                         time.time(), None))
        self.db.execute("BEGIN")
        self.db.executemany("INSERT OR REPLACE INTO beds VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.execute("COMMIT")

    # the event apply (ADR 0002) -----------------------------------------------------------------
    def apply(self, ev: Event, now: float | None = None) -> str:
        now = now or time.time()
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("SELECT 1 FROM applied_events WHERE event_id=?", (ev.event_id,)).fetchone():
                db.execute("COMMIT")
                return "duplicate"
            changes = new_states(ev)
            if any(not db.execute("SELECT 1 FROM beds WHERE bed_id=?", (b,)).fetchone() for b, _ in changes):
                db.execute("ROLLBACK")
                return "unknown_bed"
            changed = False
            for bid, (status, enc, tok, attrs) in changes:
                cur = db.execute(
                    "UPDATE beds SET status=?, encounter_id=?, patient_token=?, attributes=?, version=?, updated_at=? "
                    "WHERE bed_id=? AND version < ?",
                    (status, enc, tok, json.dumps(attrs), ev.source_seq, now, bid, ev.source_seq))
                outcome = "applied" if cur.rowcount else "stale"
                changed |= bool(cur.rowcount)
                db.execute("INSERT INTO bed_history VALUES (?,?,?,?,?,?)",
                           (bid, ev.event_id, ev.source_seq, ev.event_type, outcome, now))
            db.execute("INSERT INTO applied_events VALUES (?,?)", (ev.event_id, now))
            db.execute("INSERT INTO hospital_freshness VALUES (?,?,?) ON CONFLICT(hospital_id) DO UPDATE SET "
                       "last_event_at=MAX(last_event_at, excluded.last_event_at), "
                       "last_published_at=MAX(last_published_at, excluded.last_published_at)",
                       (ev.hospital_id, now, ev.published_at))
            db.execute("COMMIT")
            return "applied" if changed else "stale"
        except Exception:
            db.execute("ROLLBACK")
            raise

    # reads --------------------------------------------------------------------------------------
    def board(self, hospital_id: str, unit_type: str | None = None, status: str | None = None) -> list[dict]:
        q = "SELECT * FROM beds WHERE hospital_id=?"
        args: list = [hospital_id]
        if unit_type:
            q += " AND unit_type=?"; args.append(unit_type)
        if status:
            q += " AND status=?"; args.append(status)
        rows = [dict(r) for r in self.db.execute(q + " ORDER BY bed_id", args)]
        for r in rows:
            r["attributes"] = json.loads(r["attributes"] or "{}")
            r["negative_pressure"], r["telemetry"] = bool(r["negative_pressure"]), bool(r["telemetry"])
        return rows

    def bed(self, bed_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM beds WHERE bed_id=?", (bed_id,)).fetchone()
        if not r:
            return None
        d = dict(r); d["attributes"] = json.loads(d["attributes"] or "{}")
        d["negative_pressure"], d["telemetry"] = bool(d["negative_pressure"]), bool(d["telemetry"])
        return d

    def freshness(self, hospital_id: str) -> dict:
        r = self.db.execute("SELECT * FROM hospital_freshness WHERE hospital_id=?", (hospital_id,)).fetchone()
        return dict(r) if r else {"hospital_id": hospital_id, "last_event_at": None, "last_published_at": None}

    def snapshot(self) -> dict[str, tuple]:
        return {r["bed_id"]: (r["status"], r["encounter_id"], r["patient_token"], json.loads(r["attributes"] or "{}"))
                for r in self.db.execute("SELECT bed_id,status,encounter_id,patient_token,attributes FROM beds")}
