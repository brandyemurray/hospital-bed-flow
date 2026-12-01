"""Firestore implementation of the store contract (ADR 0002) for Google Cloud.

Same semantics as MemoryStore and SqliteStore: one transaction per event, dedupe on event_id,
compare-and-set on each bed's version. Collections: beds/{bed_id}, applied/{event_id},
beds/{bed_id}/history/{event_id}.

Status: written against the google-cloud-firestore API but not yet run against a live database
(the local build and tests use SQLite and the in-memory store). Run tests/test_idempotency.py's
replay against the Firestore emulator before relying on it.
"""
from __future__ import annotations

from google.cloud import firestore

from .core import Event, new_states


class FirestoreStore:  # pragma: no cover - needs Firestore or its emulator
    def __init__(self, client: firestore.Client | None = None):
        self.db = client or firestore.Client()

    def apply(self, ev: Event, now: float) -> str:
        transaction = self.db.transaction()
        applied_ref = self.db.collection("applied").document(ev.event_id)
        changes = new_states(ev)
        bed_refs = [(self.db.collection("beds").document(bid), state) for bid, state in changes]

        @firestore.transactional
        def run(tx) -> str:
            # All reads before writes, as Firestore transactions require.
            if applied_ref.get(transaction=tx).exists:
                return "duplicate"
            snaps = [(ref, ref.get(transaction=tx), state) for ref, state in bed_refs]
            if any(not snap.exists for _, snap, _ in snaps):
                return "unknown_bed"
            changed = False
            for ref, snap, (status, enc, tok, attrs) in snaps:
                newer = ev.source_seq > snap.get("version")
                if newer:
                    tx.update(ref, {"status": status, "encounter_id": enc, "patient_token": tok,
                                    "attributes": attrs, "version": ev.source_seq, "updated_at": now})
                    changed = True
                tx.set(ref.collection("history").document(ev.event_id),
                       {"source_seq": ev.source_seq, "event_type": ev.event_type,
                        "outcome": "applied" if newer else "stale", "at": now})
            tx.set(applied_ref, {"at": now, "hospital_id": ev.hospital_id})
            return "applied" if changed else "stale"

        return run(transaction)
