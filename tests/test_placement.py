"""Safety properties of placement (ADRs 0005, 0006): rules decide, the validator enforces, humans approve."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from agent import rules
from agent.agent import PlacementAgent
from agent.tools import PlacementTools


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    import os
    path = str(tmp_path_factory.mktemp("d") / "t.db")
    from bedflow.demo import build
    build(path)
    os.environ["BEDFLOW_DB"] = path
    return path


@pytest.fixture()
def tools(db):
    from bedflow.store_sqlite import SqliteStore
    return PlacementTools(SqliteStore(db))


BED = {"status": "READY", "unit_type": "MED_SURG", "negative_pressure": False, "room_type": "PRIVATE",
       "telemetry": False, "hospital_id": "H001", "held_until": None}
NEEDS = {"hospital_id": "H001", "attributes": {"acuity": "MED_SURG", "isolation": "NONE", "telemetry": False,
                                              "sex_for_room": "F", "service_line": "MEDICINE"}}


def needs(**a):
    return {"hospital_id": "H001", "attributes": NEEDS["attributes"] | a}


@pytest.mark.parametrize("patient,bed,roommate,fails", [
    (needs(), BED, None, []),
    (needs(), BED | {"status": "DIRTY"}, None, ["R01"]),
    (needs(acuity="ICU"), BED, None, ["R02"]),
    (needs(isolation="AIRBORNE"), BED, None, ["R03"]),
    (needs(isolation="AIRBORNE"), BED | {"negative_pressure": True}, None, []),
    (needs(isolation="CONTACT"), BED | {"room_type": "SEMI"}, None, ["R04"]),
    (needs(telemetry=True), BED, None, ["R05"]),
    (needs(), BED | {"room_type": "SEMI"}, {"status": "OCCUPIED", "attributes": {"sex_for_room": "M"}}, ["R06"]),
    (needs(), BED | {"room_type": "SEMI"}, {"status": "OCCUPIED", "attributes": {"sex_for_room": "F"}}, []),
    (needs(), BED | {"held_until": time.time() + 3600}, None, ["R07"]),
    (needs(), BED | {"held_until": time.time() + 6 * 3600}, None, []),
    (needs(), BED | {"hospital_id": "H002"}, None, ["R08"]),
])
def test_rules(patient, bed, roommate, fails):
    _, failed = rules.check(patient, bed, roommate)
    assert [f["rule"] for f in failed] == fails


def first_waiting(tools, hid="H017", **want):
    for r in tools.s.db.execute("SELECT encounter_id, attributes FROM bed_requests WHERE hospital_id=? AND status='WAITING'", (hid,)):
        a = json.loads(r["attributes"])
        if all(a.get(k) == v for k, v in want.items()):
            return r["encounter_id"]
    pytest.skip("no matching request")


def test_validator_rejects_ineligible_and_uncited(tools):
    enc = first_waiting(tools, isolation="NONE")
    agent = PlacementAgent(tools, llm=False)
    ctx = agent.gather(enc)
    good = agent.deterministic(ctx)[0]
    taken = next(b["bed_id"] for b in tools.s.board("H017", status="OCCUPIED"))
    bad = [
        [good | {"bed_id": taken}],                                                  # ineligible bed
        [good | {"citations": [c for c in good["citations"] if not c.startswith("bed:")]}],   # missing bed version
        [good | {"reason": "Short stay of 2 days expected.",
                 "citations": [c for c in good["citations"] if not c.startswith("prediction:")]}],  # uncited prediction
        [good | {"reason": "Good bed for " + enc}],                                  # identifier leaked
        [good | {"citations": good["citations"] + ["rule:R99"]}],                    # unknown rule (schema)
    ]
    for cands in bad:
        res = tools.propose_placement(enc, cands)
        assert res["status"] == "REJECTED_BY_VALIDATOR", cands


def test_bad_model_falls_back_to_deterministic(tools):
    enc = first_waiting(tools, isolation="NONE", acuity="MED_SURG")
    taken = next(b["bed_id"] for b in tools.s.board("H017", status="OCCUPIED"))
    calls = []

    def unsafe_llm(ctx, feedback):
        calls.append(feedback)
        return [{"rank": 1, "bed_id": taken, "reason": "Closest to the ED.", "citations": ["rule:R02"]}]
    res = PlacementAgent(tools, llm=unsafe_llm).recommend(enc)
    assert res["status"] == "PENDING_APPROVAL" and res["source"] == "deterministic"
    assert len(calls) == 2 and calls[1]          # retried once with the validator's errors


def test_no_eligible_bed_returns_closest_misses(tools):
    enc = first_waiting(tools, "H017", isolation="AIRBORNE")
    res = PlacementAgent(tools, llm=False).recommend(enc)
    if res["status"] == "NO_ELIGIBLE_BED":
        assert all(any(f["rule"] == "R03" for f in c["failed"]) for c in res["closest"])


def test_mcp_has_no_assign_or_approve_tool(db):
    import asyncio
    from agent.mcp_server import mcp
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names == {"get_bed_board", "get_patient_needs", "check_eligibility", "predict_length_of_stay", "propose_placement"}


def test_approval_rechecks_current_bed_state(db):
    from bedflow import api
    client = TestClient(api.app)
    enc = first_waiting(api.tools, "H042", isolation="NONE")
    prop = client.post(f"/encounters/{enc}/recommend").json()
    assert prop["status"] == "PENDING_APPROVAL"
    body = json.loads(api.store.db.execute("SELECT body FROM proposals WHERE proposal_id=?", (prop["proposal_id"],)).fetchone()[0])
    bed = body["candidates"][0]["bed_id"]
    # someone else's admission lands in that bed before the nurse approves
    from bedflow.core import Event
    seq = api.store.db.execute("SELECT MAX(source_seq) FROM bed_history WHERE event_id LIKE 'H042-%'").fetchone()[0] + 1
    api.store.apply(Event(f"H042-ADT-{seq:09d}", "ADMIT", "H042", seq, time.time(), time.time(), bed,
                          encounter_id="E-000000000001", attributes={}))
    r = client.post(f"/proposals/{prop['proposal_id']}/approve", json={"user": "rn.test"})
    assert r.status_code == 409
    # a fresh recommendation can then be approved, and the EHR's admit lands on the board
    api.store.db.execute("UPDATE proposals SET status='EXPIRED' WHERE proposal_id=?", (prop["proposal_id"],))
    prop2 = client.post(f"/encounters/{enc}/recommend").json()
    ok = client.post(f"/proposals/{prop2['proposal_id']}/approve", json={"user": "rn.test"}).json()
    assert ok["status"] == "APPROVED" and ok["board_update"] == "applied"
    assert api.store.bed(ok["bed_id"])["status"] == "OCCUPIED"
