"""The five placement tools (docs/03-agent-tools.md). Plain functions over the store; the MCP server and
the agent both call these, so the safety checks live in one place."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

import jsonschema

from bedflow.store_sqlite import SqliteStore

from . import rules

PROPOSAL_SCHEMA = json.loads((Path(__file__).parents[1] / "schemas/placement-proposal.schema.json").read_text())
_ID_LIKE = re.compile(r"\b[EP]-[0-9a-f]{12}\b")
_STAY_WORDS = re.compile(r"\b(stay|day|days|discharg)", re.I)


class ToolError(ValueError):
    pass


class PlacementTools:
    def __init__(self, store: SqliteStore, model_version: str = "los-bqml-v1"):
        self.s = store
        self.model_version = model_version

    # read tools -----------------------------------------------------------------------------------
    def get_bed_board(self, hospital_id: str, unit_type: str | None = None, status: str | None = None) -> dict:
        beds = self.s.board(hospital_id, unit_type, status)
        allb = self.s.board(hospital_id)
        occ: dict[str, list[int]] = {}
        for b in allb:
            occ.setdefault(b["unit_id"], [0, 0])
            occ[b["unit_id"]][0] += b["status"] == "OCCUPIED"
            occ[b["unit_id"]][1] += 1
        by_room = {}
        for b in allb:
            by_room.setdefault(b["room_id"], []).append(b)
        fresh = self.s.freshness(hospital_id)
        out = []
        for b in beds[:200]:
            mate = next((m for m in by_room[b["room_id"]] if m["bed_id"] != b["bed_id"]), None)
            out.append({
                "bed_id": b["bed_id"], "unit_id": b["unit_id"], "unit_type": b["unit_type"], "status": b["status"],
                "version": b["version"], "room_type": b["room_type"], "negative_pressure": b["negative_pressure"],
                "telemetry": b["telemetry"], "unit_specialty": b["unit_specialty"], "held_until": b["held_until"],
                "roommate_sex": (mate["attributes"].get("sex_for_room") if mate and mate["status"] == "OCCUPIED" else None),
                "unit_occupancy_pct": round(100 * occ[b["unit_id"]][0] / occ[b["unit_id"]][1], 1),
                "unit_turnover_beds": sum(m["status"] in ("DIRTY", "CLEANING") for m in allb if m["unit_id"] == b["unit_id"]),
            })
        lag = time.time() - fresh["last_event_at"] if fresh["last_event_at"] else None
        return {"hospital_id": hospital_id, "beds": out, "board_lag_seconds": lag}

    def get_patient_needs(self, encounter_id: str) -> dict:
        r = self.s.db.execute("SELECT * FROM bed_requests WHERE encounter_id=?", (encounter_id,)).fetchone()
        if not r:
            raise ToolError("unknown encounter")
        return {"encounter_id": encounter_id, "hospital_id": r["hospital_id"], "attributes": json.loads(r["attributes"]),
                "age_band": r["age_band"], "waiting_since": r["waiting_since"], "status": r["status"]}

    def check_eligibility(self, encounter_id: str, bed_ids: list[str]) -> dict:
        if len(bed_ids) > 50:
            raise ToolError("at most 50 beds per call")
        needs = self.get_patient_needs(encounter_id)
        results = []
        for bid in bed_ids:
            bed = self.s.bed(bid)
            if not bed:
                results.append({"bed_id": bid, "eligible": False, "passed": [], "failed": [{"rule": "R08", "reason": "unknown bed"}]})
                continue
            mate = self.s.db.execute("SELECT bed_id FROM beds WHERE room_id=? AND bed_id<>?", (bed["room_id"], bid)).fetchone()
            roommate = self.s.bed(mate["bed_id"]) if mate else None
            passed, failed = rules.check(needs, bed, roommate)
            results.append({"bed_id": bid, "version": bed["version"], "eligible": not failed, "passed": passed, "failed": failed})
        return {"rules_version": rules.RULES_VERSION, "results": results}

    def predict_length_of_stay(self, encounter_id: str) -> dict:
        r = self.s.db.execute("SELECT * FROM predictions WHERE encounter_id=? ORDER BY scored_at DESC LIMIT 1",
                              (encounter_id,)).fetchone()
        if not r:
            raise ToolError("no prediction yet")
        return dict(r)

    # the one write tool ---------------------------------------------------------------------------
    def propose_placement(self, encounter_id: str, candidates: list[dict], source: str = "agent") -> dict:
        needs = self.get_patient_needs(encounter_id)
        errors: list[str] = []
        pred = None
        try:
            pred = self.predict_length_of_stay(encounter_id)
        except ToolError:
            pass
        proposal = {
            "proposal_id": "PR-" + uuid.uuid4().hex[:10], "encounter_id": encounter_id,
            "hospital_id": needs["hospital_id"], "status": "PENDING_APPROVAL",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "candidates": candidates,
            "rules_version": rules.RULES_VERSION, "model_version": pred["model_version"] if pred else "none",
            "decided_by": None, "decided_at": None, "decision_note": None,
        }
        try:
            jsonschema.validate(proposal, PROPOSAL_SCHEMA)
        except jsonschema.ValidationError as e:
            errors.append(f"schema: {e.message}")
        ranks = [c.get("rank") for c in candidates]
        if sorted(ranks) != list(range(1, len(candidates) + 1)):
            errors.append("ranks must be 1..n without gaps")
        elig = {r["bed_id"]: r for r in self.check_eligibility(encounter_id, [c.get("bed_id", "") for c in candidates])["results"]}
        for c in candidates:
            bid, cites, reason = c.get("bed_id", ""), set(c.get("citations", [])), c.get("reason", "")
            e = elig.get(bid)
            if not e or not e["eligible"]:
                errors.append(f"{bid}: not eligible ({', '.join(f['rule'] for f in (e or {}).get('failed', []))})")
                continue
            if f"bed:{bid}@v{e['version']}" not in cites:
                errors.append(f"{bid}: must cite the current bed version bed:{bid}@v{e['version']}")
            if not any(x.startswith("rule:") for x in cites):
                errors.append(f"{bid}: must cite at least one rule")
            if any(x.startswith("rule:") and x[5:] not in e["passed"] for x in cites):
                errors.append(f"{bid}: cites a rule that did not pass")
            if _STAY_WORDS.search(reason) and not (pred and f"prediction:{pred['prediction_id']}" in cites):
                errors.append(f"{bid}: mentions length of stay without citing the prediction")
            if _ID_LIKE.search(reason):
                errors.append(f"{bid}: reason contains an identifier")
        if errors:
            return {"status": "REJECTED_BY_VALIDATOR", "errors": errors}
        self.s.db.execute("INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?,?)",
                          (proposal["proposal_id"], encounter_id, needs["hospital_id"], "PENDING_APPROVAL",
                           time.time(), json.dumps(proposal | {"source": source}), None, None, None))
        return {"proposal_id": proposal["proposal_id"], "status": "PENDING_APPROVAL"}
