"""Bed board API and UI. Humans approve placements here, and only here (ADR 0005/0006).

    python -m bedflow.demo && uvicorn bedflow.api:app --reload      # then open http://localhost:8000
"""
from __future__ import annotations

import json
import os
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from agent.agent import PlacementAgent
from agent.tools import PlacementTools
from . import telemetry
from .core import Event
from .store_sqlite import SqliteStore

store = SqliteStore(os.getenv("BEDFLOW_DB", "bedflow.db"))
tools = PlacementTools(store)
agent = PlacementAgent(tools)
tel = telemetry.setup("bed-board-api")
app = FastAPI(title="Bed Flow", description="Bed board and nurse-approved placement (synthetic data)")
PROPOSAL_TTL_S = 20 * 60


class Decision(BaseModel):
    user: str
    rank: int = 1
    note: str | None = None


@app.get("/hospitals/{hospital_id}/board")
def board(hospital_id: str, unit_type: str | None = None, status: str | None = None):
    return tools.get_bed_board(hospital_id, unit_type, status)


@app.get("/hospitals/{hospital_id}/freshness")
def freshness(hospital_id: str):
    f = store.freshness(hospital_id)
    f["lag_seconds"] = (time.time() - f["last_event_at"]) if f["last_event_at"] else None
    return f


@app.get("/hospitals/{hospital_id}/requests")
def requests_(hospital_id: str):
    rows = store.db.execute("SELECT * FROM bed_requests WHERE hospital_id=? ORDER BY waiting_since", (hospital_id,))
    out = []
    for r in rows:
        d = dict(r); d["attributes"] = json.loads(d["attributes"])
        p = store.db.execute("SELECT * FROM proposals WHERE encounter_id=? ORDER BY created_at DESC LIMIT 1",
                             (d["encounter_id"],)).fetchone()
        d["proposal"] = json.loads(p["body"]) | {"status": p["status"]} if p else None
        out.append(d)
    return out


@app.post("/encounters/{encounter_id}/recommend")
def recommend(encounter_id: str):
    with tel["tracer"].start_as_current_span("recommend_placement"):
        return agent.recommend(encounter_id)


@app.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: str, d: Decision):
    p = store.db.execute("SELECT * FROM proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
    if not p or p["status"] != "PENDING_APPROVAL":
        raise HTTPException(409, "proposal is not pending")
    if time.time() - p["created_at"] > PROPOSAL_TTL_S:
        store.db.execute("UPDATE proposals SET status='EXPIRED' WHERE proposal_id=?", (proposal_id,))
        raise HTTPException(409, "proposal expired; request a new recommendation")
    body = json.loads(p["body"])
    cand = next((c for c in body["candidates"] if c["rank"] == d.rank), None)
    if not cand:
        raise HTTPException(400, "no candidate with that rank")
    # Re-check at the current bed version: the bed may have been taken since the proposal (failure mode F9).
    check = tools.check_eligibility(p["encounter_id"], [cand["bed_id"]])["results"][0]
    if not check["eligible"]:
        raise HTTPException(409, {"message": "bed is no longer eligible", "failed": check["failed"]})
    now = time.time()
    store.db.execute("UPDATE proposals SET status='APPROVED', decided_by=?, decided_at=?, decision_note=? "
                     "WHERE proposal_id=?", (d.user, now, d.note, proposal_id))
    store.db.execute("UPDATE bed_requests SET status='PLACED' WHERE encounter_id=?", (p["encounter_id"],))
    # The approved placement goes to the EHR's bed-request workflow; the EHR's A01/A02 then comes back as an
    # event. The demo plays the EHR's part so the loop closes on the board.
    req = tools.get_patient_needs(p["encounter_id"])
    hid = p["hospital_id"]
    seq = (store.db.execute("SELECT MAX(source_seq) FROM bed_history WHERE event_id LIKE ?", (hid + "-%",)).fetchone()[0] or 0) + 1
    ev = Event(event_id=f"{hid}-ADT-{seq:09d}", event_type="ADMIT", hospital_id=hid, source_seq=seq,
               occurred_at=now, published_at=now, bed_id=cand["bed_id"], unit_id=cand["bed_id"].split("-")[1],
               encounter_id=p["encounter_id"], patient_token="P-" + p["encounter_id"][2:],
               attributes=req["attributes"])
    outcome = store.apply(ev.validate(), now)
    return {"status": "APPROVED", "bed_id": cand["bed_id"], "board_update": outcome, "approved_by": d.user}


@app.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: str, d: Decision):
    cur = store.db.execute("UPDATE proposals SET status='REJECTED', decided_by=?, decided_at=?, decision_note=? "
                           "WHERE proposal_id=? AND status='PENDING_APPROVAL'", (d.user, time.time(), d.note, proposal_id))
    if not cur.rowcount:
        raise HTTPException(409, "proposal is not pending")
    return {"status": "REJECTED"}


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/ui/H017")


@app.get("/ui/{hospital_id}", response_class=HTMLResponse, include_in_schema=False)
def ui(hospital_id: str):
    return UI.replace("__HOSPITAL__", hospital_id)


UI = r"""<!doctype html><html><head><meta charset="utf-8"><title>Bed Flow · __HOSPITAL__</title>
<style>
:root{--ink:#15292E;--muted:#55686C;--teal:#2B6270;--deep:#173F49;--mist:#DCEAE7;--rule:#C9DAD6;--coral:#DE5C63;--paper:#F2F6F5}
body{font-family:Inter,system-ui,sans-serif;margin:0;background:var(--paper);color:var(--ink)}
header{background:var(--deep);color:#fff;padding:14px 24px;display:flex;justify-content:space-between;align-items:center}
header h1{font-size:18px;margin:0} .fresh{font-size:13px;opacity:.9}
main{display:grid;grid-template-columns:1fr 460px;gap:20px;padding:20px 24px}
.unit{background:#fff;border:1px solid var(--rule);border-radius:10px;padding:10px 12px;margin-bottom:12px}
.unit h3{margin:0 0 8px;font-size:13px;color:var(--muted)} .beds{display:flex;flex-wrap:wrap;gap:4px}
.bed{width:44px;height:26px;border-radius:5px;font-size:10px;display:flex;align-items:center;justify-content:center;color:#fff}
.READY{background:#3E9B6E}.OCCUPIED{background:var(--teal)}.DIRTY{background:#C9A23A}.CLEANING{background:#D8B85C}.BLOCKED{background:#9AA9AC}
.held{outline:2px dashed var(--coral)} .bed.lg{display:inline-flex;width:auto;padding:0 10px;margin-right:6px} .legend span{display:inline-block;margin-right:10px;font-size:12px}
.card{background:#fff;border:1px solid var(--rule);border-radius:10px;padding:12px;margin-bottom:10px;font-size:13px}
button{background:var(--teal);color:#fff;border:0;border-radius:6px;padding:6px 10px;cursor:pointer;font-size:12px}
button.no{background:#fff;color:var(--coral);border:1px solid var(--coral)} .cand{border-top:1px solid var(--mist);padding:8px 0}
.cite{font-family:ui-monospace,monospace;font-size:11px;color:var(--muted)} .tag{background:var(--mist);border-radius:4px;padding:1px 6px;font-size:11px;margin-right:4px}
.note{font-size:12px;color:var(--muted)}
</style></head><body>
<header><h1>Bed Flow · Riverbend Health · __HOSPITAL__ <span style="opacity:.6;font-weight:400">(synthetic data)</span></h1><div class="fresh" id="fresh"></div></header>
<main><section><div class="legend"><span class="bed READY lg">ready</span><span class="bed OCCUPIED lg">occupied</span><span class="bed DIRTY lg">dirty</span><span class="bed CLEANING lg">cleaning</span><span class="bed BLOCKED lg">blocked</span> <span class="note">dashed = held for a scheduled admission</span></div><div id="board"></div></section>
<aside><h2 style="font-size:16px">ED patients waiting for a bed</h2><p class="note">The agent recommends; a charge nurse approves. Nothing is assigned without approval.</p><div id="reqs"></div></aside></main>
<script>
const H="__HOSPITAL__", USER="charge.nurse.demo";
async function j(u,o){const r=await fetch(u,o);const b=await r.json();if(!r.ok)throw b;return b}
async function load(){
 const b=await j(`/hospitals/${H}/board`), f=await j(`/hospitals/${H}/freshness`);
 const L=f.lag_seconds;document.getElementById('fresh').textContent=L==null?'no events yet':(L<90?`Board updated ${Math.round(L)} s ago`:`Board updated ${Math.round(L/60)} min ago`);
 const units={};b.beds.forEach(x=>(units[x.unit_id]=units[x.unit_id]||[]).push(x));
 const all=await j(`/hospitals/${H}/board?status=OCCUPIED`);
 document.getElementById('board').innerHTML=Object.entries(units).map(([u,bs])=>`<div class="unit"><h3>${u} · ${bs[0].unit_type.replace('_','/')} · ${bs[0].unit_specialty.toLowerCase()} · ${bs[0].unit_occupancy_pct}% occupied</h3><div class="beds">${bs.map(x=>`<div class="bed ${x.status} ${x.held_until?'held':''}" title="${x.bed_id} v${x.version}${x.negative_pressure?' · negative pressure':''}">${x.bed_id.split('-')[2]}</div>`).join('')}</div></div>`).join('');
 const rs=await j(`/hospitals/${H}/requests`);
 document.getElementById('reqs').innerHTML=rs.map(r=>{const a=r.attributes,p=r.proposal;
  let body=`<div><span class="tag">${a.acuity}</span><span class="tag">${a.service_line.toLowerCase()}</span>${a.isolation!='NONE'?`<span class="tag">${a.isolation.toLowerCase()} isolation</span>`:''}${a.telemetry?'<span class="tag">telemetry</span>':''}<span class="tag">waiting ${Math.round((Date.now()/1000-r.waiting_since)/60)} min</span></div>`;
  if(r.status=='PLACED') body+=`<p><b>Placed</b> (approved)</p>`;
  else if(p&&p.status=='PENDING_APPROVAL') body+=p.candidates.map(c=>`<div class="cand"><b>#${c.rank} ${c.bed_id}</b> <span class="note">(${p.source})</span><br>${c.reason}<div class="cite">${c.citations.join(' · ')}</div><button onclick="approve('${p.proposal_id}',${c.rank})">Approve</button> <button class="no" onclick="rejectP('${p.proposal_id}')">Reject</button></div>`).join('');
  else body+=`<p><button onclick="rec('${r.encounter_id}')">Find a bed</button></p>`;
  return `<div class="card">${body}<div id="m-${r.encounter_id}" class="note"></div></div>`}).join('');
}
async function rec(e){const r=await j(`/encounters/${e}/recommend`,{method:'POST'});if(r.status=='NO_ELIGIBLE_BED'){document.getElementById('m-'+e).textContent='No eligible bed. Closest: '+r.closest.map(c=>c.bed_id+' ('+c.failed.map(f=>f.rule+': '+f.reason).join('; ')+')').join(' | ');return}load()}
async function approve(p,rank){try{await j(`/proposals/${p}/approve`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({user:USER,rank})})}catch(e){alert(JSON.stringify(e.detail||e))}load()}
async function rejectP(p){await j(`/proposals/${p}/reject`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({user:USER,note:'demo'})});load()}
load();setInterval(load,5000);
</script></body></html>"""
