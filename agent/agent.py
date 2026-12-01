"""Placement agent: rules filter, AI (or the deterministic scorer) ranks and explains, a human approves.

The language model is optional. With no model configured, or if the model's proposal fails
validation twice, the deterministic scorer produces the proposal (ADR 0005), so placement never
depends on the model being available.
"""
from __future__ import annotations

import json
import os

from .tools import PlacementTools, ToolError


def score(bed: dict, needs: dict, pred: dict | None) -> tuple[float, list[str]]:
    """Transparent ranking among eligible beds. Returns (score, plain-English factors)."""
    a = needs["attributes"]
    s, why = 0.0, []
    if bed["unit_specialty"] == a["service_line"]:
        s += 3; why.append(f"{bed['unit_id']} is a {bed['unit_specialty'].lower()} unit, matching the service line")
    s += 2 * (1 - bed["unit_occupancy_pct"] / 100)
    why.append(f"unit is {bed['unit_occupancy_pct']:.0f}% occupied")
    if pred:
        days = pred["predicted_days"]
        if days > 4 and bed["room_type"] == "PRIVATE" and bed["unit_type"] != "ICU":
            s += 1; why.append(f"predicted stay about {days:.1f} days suits a private room")
        elif days <= 2 and bed["unit_turnover_beds"] >= 2:
            s += 1; why.append(f"predicted stay about {days:.1f} days; unit turns beds over quickly")
    if bed["room_type"] == "PRIVATE" and a["isolation"] == "NONE":
        s += 0.25
    return s, why


class PlacementAgent:
    def __init__(self, tools: PlacementTools, llm=None):
        self.t = tools
        self.llm = llm if llm is not None else _default_llm()

    def gather(self, encounter_id: str) -> dict:
        needs = self.t.get_patient_needs(encounter_id)
        board = self.t.get_bed_board(needs["hospital_id"], unit_type=needs["attributes"]["acuity"], status="READY")
        ids = [b["bed_id"] for b in board["beds"]][:50]
        elig = self.t.check_eligibility(encounter_id, ids)["results"] if ids else []
        ok = {r["bed_id"]: r for r in elig if r["eligible"]}
        try:
            pred = self.t.predict_length_of_stay(encounter_id)
        except ToolError:
            pred = None
        beds = [b for b in board["beds"] if b["bed_id"] in ok]
        misses = sorted((r for r in elig if not r["eligible"]), key=lambda r: len(r["failed"]))[:3]
        return {"needs": needs, "eligible": beds, "eligibility": ok, "pred": pred, "misses": misses}

    def deterministic(self, ctx: dict) -> list[dict]:
        ranked = sorted(ctx["eligible"], key=lambda b: -score(b, ctx["needs"], ctx["pred"])[0])[:3]
        out = []
        for i, b in enumerate(ranked, 1):
            _, why = score(b, ctx["needs"], ctx["pred"])
            cites = [f"rule:{r}" for r in ctx["eligibility"][b["bed_id"]]["passed"]] + [f"bed:{b['bed_id']}@v{b['version']}"]
            if ctx["pred"] and any("stay" in w for w in why):
                cites.append(f"prediction:{ctx['pred']['prediction_id']}")
            text = "; ".join(why)
            reason = ("Meets all placement rules. " + text[:1].upper() + text[1:] + ".")[:400]
            out.append({"rank": i, "bed_id": b["bed_id"], "reason": reason, "citations": cites})
        return out

    def recommend(self, encounter_id: str) -> dict:
        ctx = self.gather(encounter_id)
        if not ctx["eligible"]:
            return {"status": "NO_ELIGIBLE_BED",
                    "closest": [{"bed_id": m["bed_id"], "failed": m["failed"]} for m in ctx["misses"]]}
        if self.llm:
            feedback = None
            for _ in range(2):
                try:
                    cands = self.llm(ctx, feedback)
                except Exception as e:                       # model down or malformed output
                    feedback = [f"model error: {e}"]
                    break
                res = self.t.propose_placement(encounter_id, cands, source="llm")
                if res["status"] == "PENDING_APPROVAL":
                    return res | {"source": "llm"}
                feedback = res["errors"]
        res = self.t.propose_placement(encounter_id, self.deterministic(ctx), source="deterministic")
        return res | {"source": "deterministic"}


def _default_llm():
    """Claude via the Anthropic API if configured. In production: a BAA-covered Vertex AI endpoint (ADR 0009)."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic()
    model = os.getenv("PLACEMENT_MODEL", "claude-haiku-4-5")

    def call(ctx: dict, feedback: list[str] | None) -> list[dict]:
        beds = [{k: b[k] for k in ("bed_id", "version", "unit_id", "unit_specialty", "room_type", "unit_occupancy_pct",
                                   "unit_turnover_beds")} | {"passed_rules": ctx["eligibility"][b["bed_id"]]["passed"]}
                for b in ctx["eligible"][:20]]
        prompt = {
            "task": "Rank up to 3 of these eligible beds for this patient, best first. Every bed here already passed "
                    "the safety rules. Explain each in 1-2 sentences a charge nurse would accept.",
            "patient_needs": ctx["needs"]["attributes"],
            "length_of_stay_prediction": ctx["pred"],
            "eligible_beds": beds,
            "citation_format": "rule:R01, bed:<bed_id>@v<version>, prediction:<prediction_id> (required if you mention stay length)",
            "output": "JSON list of {rank, bed_id, reason, citations}. No other text. No patient or encounter IDs in reasons.",
        }
        if feedback:
            prompt["fix_these_validation_errors"] = feedback
        msg = client.messages.create(model=model, max_tokens=800, messages=[{"role": "user", "content": json.dumps(prompt)}])
        text = msg.content[0].text.strip()
        return json.loads(text[text.index("["): text.rindex("]") + 1])
    return call
