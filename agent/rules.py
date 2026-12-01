"""Deterministic eligibility rules (ADR 0005). These decide which beds are allowed; AI never does."""
from __future__ import annotations

import time

RULES_VERSION = "rules-2026.12.1"

RULES = {
    "R01": "The bed is ready: clean, unblocked, unoccupied",
    "R02": "The unit's level of care matches the patient's acuity",
    "R03": "Airborne isolation requires a negative-pressure room",
    "R04": "Contact or droplet isolation requires a private room",
    "R05": "Patients needing telemetry get a telemetry-capable bed",
    "R06": "In a semi-private room, the roommate's sex for room assignment matches",
    "R07": "The bed is not held for a scheduled admission in the next 4 hours",
    "R08": "The bed is in the patient's hospital",
}


def check(needs: dict, bed: dict, roommate: dict | None, now: float | None = None) -> tuple[list[str], list[dict]]:
    """Return (passed rule IDs, failed [{rule, reason}]) for one patient and one bed."""
    now = now or time.time()
    a = needs["attributes"]
    passed, failed = [], []

    def rule(rid: str, ok: bool, why: str):
        (passed.append(rid) if ok else failed.append({"rule": rid, "reason": why}))

    rule("R01", bed["status"] == "READY", f"bed is {bed['status'].lower()}")
    rule("R02", bed["unit_type"] == a["acuity"], f"{bed['unit_type']} unit, patient needs {a['acuity']}")
    rule("R03", a["isolation"] != "AIRBORNE" or bed["negative_pressure"], "airborne isolation needs negative pressure")
    rule("R04", a["isolation"] not in ("CONTACT", "DROPLET") or bed["room_type"] == "PRIVATE",
         f"{a['isolation'].lower()} isolation needs a private room")
    rule("R05", (not a["telemetry"]) or bed["telemetry"], "patient needs telemetry; bed has none")
    rm_ok = True
    if bed["room_type"] == "SEMI" and roommate and roommate["status"] == "OCCUPIED":
        rm_sex = (roommate.get("attributes") or {}).get("sex_for_room")
        rm_ok = rm_sex == a["sex_for_room"] and (roommate.get("attributes") or {}).get("isolation", "NONE") == "NONE"
    rule("R06", rm_ok, "roommate's sex for room assignment or isolation doesn't match")
    held = bed.get("held_until")   # time of a scheduled admission this bed is reserved for
    rule("R07", not held or held <= now or held > now + 4 * 3600, "held for a scheduled admission within 4 hours")
    rule("R08", bed["hospital_id"] == needs["hospital_id"], "different hospital")
    return passed, failed
