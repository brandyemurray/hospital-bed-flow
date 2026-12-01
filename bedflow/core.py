"""Canonical events and the one place bed-state rules live.

Every event fully determines the new state of each bed it touches (it is never a
delta). That property, plus per-bed versions taken from the hospital's
`source_seq`, is what makes the board converge to the same answer no matter how
many duplicates arrive or in what order (ADR 0002).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

EVENT_TYPES = {"ADMIT", "TRANSFER", "DISCHARGE", "CANCEL_ADMIT", "CANCEL_DISCHARGE",
               "BED_DIRTY", "BED_CLEANING", "BED_READY", "BED_BLOCKED", "BED_UNBLOCKED"}
ADT_TYPES = {"ADMIT", "TRANSFER", "DISCHARGE", "CANCEL_ADMIT", "CANCEL_DISCHARGE"}
_EVENT_ID = re.compile(r"^H[0-9]{3}-[A-Z]+-[A-Za-z0-9]+$")
_BED_ID = re.compile(r"^H[0-9]{3}-[A-Z0-9]+-[0-9]{2,3}[A-B]?$")


class InvalidEvent(ValueError):
    pass


@dataclass(slots=True)
class Event:
    event_id: str
    event_type: str
    hospital_id: str
    source_seq: int
    occurred_at: float          # epoch seconds (ISO-8601 on the wire)
    published_at: float
    bed_id: str
    unit_id: str = ""
    from_bed_id: str | None = None
    encounter_id: str | None = None
    patient_token: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    schema_version: int = 1

    def validate(self) -> "Event":
        """Fast structural checks mirroring schemas/adt-event.schema.json (full JSON Schema check runs at the edge)."""
        if self.schema_version != 1:
            raise InvalidEvent("unsupported schema_version")
        if self.event_type not in EVENT_TYPES:
            raise InvalidEvent(f"unknown event_type {self.event_type}")
        if not _EVENT_ID.match(self.event_id) or not self.event_id.startswith(self.hospital_id):
            raise InvalidEvent("bad event_id")
        if not _BED_ID.match(self.bed_id) or not self.bed_id.startswith(self.hospital_id):
            raise InvalidEvent("bad bed_id")
        if self.event_type == "TRANSFER" and not self.from_bed_id:
            raise InvalidEvent("TRANSFER needs from_bed_id")
        if self.event_type in ("ADMIT", "TRANSFER", "CANCEL_DISCHARGE") and not self.encounter_id:
            raise InvalidEvent(f"{self.event_type} needs encounter_id")
        if self.source_seq < 0:
            raise InvalidEvent("negative source_seq")
        return self

    def to_wire(self) -> dict[str, Any]:
        from datetime import datetime, timezone
        iso = lambda t: datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        d = {k: getattr(self, k) for k in self.__slots__}
        d["occurred_at"], d["published_at"] = iso(self.occurred_at), iso(self.published_at)
        return d


# A bed's state: (status, encounter_id, patient_token, attributes)
EMPTY = ("READY", None, None, {})


def new_states(ev: Event) -> list[tuple[str, tuple]]:
    """The full new state of every bed this event touches."""
    occ = ("OCCUPIED", ev.encounter_id, ev.patient_token, dict(ev.attributes))
    t = ev.event_type
    if t == "ADMIT":
        return [(ev.bed_id, occ)]
    if t == "TRANSFER":
        return [(ev.from_bed_id, ("DIRTY", None, None, {})), (ev.bed_id, occ)]
    if t == "DISCHARGE":
        return [(ev.bed_id, ("DIRTY", None, None, {}))]
    if t == "CANCEL_ADMIT":
        return [(ev.bed_id, ("READY", None, None, {}))]
    if t == "CANCEL_DISCHARGE":
        return [(ev.bed_id, occ)]
    status = {"BED_DIRTY": "DIRTY", "BED_CLEANING": "CLEANING", "BED_READY": "READY",
              "BED_BLOCKED": "BLOCKED", "BED_UNBLOCKED": "READY"}[t]
    return [(ev.bed_id, (status, None, None, {}))]


@dataclass(slots=True)
class BedState:
    status: str = "READY"
    encounter_id: str | None = None
    patient_token: str | None = None
    attributes: dict = field(default_factory=dict)
    version: int = -1
    updated_at: float = 0.0

    def as_tuple(self) -> tuple:
        return (self.status, self.encounter_id, self.patient_token, self.attributes)


class MemoryStore:
    """In-memory store with Firestore-style semantics: a transaction per event, compare-and-set on version.

    Used by the load test and as the reference model in tests. `store_sqlite.SqliteStore` implements
    the same contract for the API.
    """

    def __init__(self, bed_ids, keep_history: bool = False):
        self.beds: dict[str, BedState] = {b: BedState() for b in bed_ids}
        self.applied: set[str] = set()
        self.keep_history = keep_history
        self.history: list[tuple[str, str, int, str]] = []
        self.counts = {"applied": 0, "duplicate": 0, "stale": 0, "unknown_bed": 0}

    def seed(self, census: dict[str, tuple]) -> None:
        """Load the go-live census at version 0."""
        for bid, (status, enc, tok, attrs) in census.items():
            b = self.beds.setdefault(bid, BedState())
            b.status, b.encounter_id, b.patient_token, b.attributes, b.version = status, enc, tok, dict(attrs), 0

    def apply(self, ev: Event, now: float) -> str:
        if ev.event_id in self.applied:
            self.counts["duplicate"] += 1
            return "duplicate"
        changes = new_states(ev)
        if any(bid not in self.beds for bid, _ in changes):
            self.counts["unknown_bed"] += 1
            return "unknown_bed"
        changed = False
        for bid, (status, enc, tok, attrs) in changes:
            cur = self.beds[bid]
            if ev.source_seq > cur.version:          # compare-and-set
                cur.status, cur.encounter_id, cur.patient_token, cur.attributes = status, enc, tok, attrs
                cur.version, cur.updated_at = ev.source_seq, now
                changed = True
            if self.keep_history:
                self.history.append((bid, ev.event_id, ev.source_seq, "applied" if ev.source_seq == cur.version else "stale"))
        self.applied.add(ev.event_id)
        outcome = "applied" if changed else "stale"
        self.counts[outcome] += 1
        return outcome

    def snapshot(self) -> dict[str, tuple]:
        return {b: s.as_tuple() for b, s in self.beds.items()}


class NaiveStore(MemoryStore):
    """What many first versions do: apply in arrival order, no dedupe, no versions. For comparison only."""

    def apply(self, ev: Event, now: float) -> str:
        for bid, (status, enc, tok, attrs) in new_states(ev):
            if bid in self.beds:
                cur = self.beds[bid]
                cur.status, cur.encounter_id, cur.patient_token, cur.attributes = status, enc, tok, attrs
        self.counts["applied"] += 1
        return "applied"
