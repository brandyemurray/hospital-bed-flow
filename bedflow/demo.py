"""Seed a local demo database: the network, a go-live census, a day of chaotic events, ED patients
waiting for beds, and length-of-stay predictions.

    python -m bedflow.demo            # writes bedflow.db
"""
from __future__ import annotations

import json
import random
import time
import uuid

import numpy as np
import pandas as pd

from .network import build_network
from .simulator import chaos, clean_stream, patient_attributes, token, truth
from .store_sqlite import SqliteStore

DEMO_HOSPITALS = ["H017", "H042", "H101"]


def build(path: str = "bedflow.db", hours: float = 24) -> SqliteStore:
    import os
    if os.path.exists(path):
        os.remove(path)
    net = build_network()
    s = SqliteStore(path)
    rng = random.Random(3)
    now = time.time()
    for i, (hid, h) in enumerate(net.items()):
        census, events = clean_stream(h, hours=hours, seed=1000 + i, start_ts=now - hours * 3600)
        if hid in DEMO_HOSPITALS:
            shift = (now - 45) - max(e.occurred_at for e in events)     # last event 45 s ago
            for e in events:
                e.occurred_at += shift
            s.load_beds(h.beds, census)
            ch = chaos(events, seed=5000 + i)
            for ev in ch:
                ev.published_at = ev.occurred_at
                s.apply(ev, now=min(now, ev.occurred_at + rng.uniform(0.2, 1.8)))
            exp = truth(events, census)
            got = {k: v for k, v in s.snapshot().items() if k.startswith(hid)}
            assert got == exp, f"board mismatch at {hid}"
    # hold two ready beds for scheduled surgical admissions in the next hours
    for hid in DEMO_HOSPITALS:
        ready = [b["bed_id"] for b in s.board(hid, unit_type="MED_SURG", status="READY")][:2]
        for bid in ready:
            s.db.execute("UPDATE beds SET held_until=? WHERE bed_id=?", (now + 2 * 3600, bid))
    # ED patients waiting for beds
    reqs = []
    for hid in DEMO_HOSPITALS:
        for k in range(6):
            n = int(hid[1:]) * 1000 + k
            attrs = patient_attributes(rng)
            if k == 0:
                attrs |= {"acuity": "MED_SURG", "isolation": "AIRBORNE", "telemetry": False}
            reqs.append((token("E", 9_000_000 + n), hid, json.dumps(attrs), rng.choice(["18-39", "40-64", "65-79", "80+"]),
                         now - rng.uniform(600, 9000), "WAITING"))
    s.db.executemany("INSERT INTO bed_requests VALUES (?,?,?,?,?,?)", reqs)
    score_requests(s)
    return s


def score_requests(s: SqliteStore, model_version: str = "los-bqml-v1") -> None:
    """Stand-in for 04_predict.sql: train the local model and score waiting encounters."""
    from ml.validate_local import prep
    from ml.los_data import generate
    from sklearn.ensemble import HistGradientBoostingRegressor
    df = generate(n=40_000)
    train = df[df.admit_date < "2026-01-01"]
    m = HistGradientBoostingRegressor(max_iter=200, categorical_features="from_dtype", random_state=7)
    m.fit(prep(train), np.log1p(train.los_days))
    resid = np.log1p(train.los_days) - m.predict(prep(train))
    smear = float(np.mean(np.exp(resid)))
    q10, q90 = np.quantile(resid, [0.1, 0.9])
    rows = [dict(r) for r in s.db.execute("SELECT * FROM bed_requests WHERE status='WAITING'")]
    feats = pd.DataFrame([{
        "service_line": json.loads(r["attributes"])["service_line"], "acuity": json.loads(r["attributes"])["acuity"],
        "age_band": r["age_band"], "admit_source": "ED", "prior_admits_12m": 0,
        "isolation": json.loads(r["attributes"])["isolation"], "weekday": time.localtime().tm_wday,
        "admit_hour": time.localtime().tm_hour, "hospital_size": "REGIONAL"} for r in rows])
    logp = m.predict(prep(feats))
    for r, lp in zip(rows, logp):
        s.db.execute("INSERT INTO predictions VALUES (?,?,?,?,?,?,?)",
                     ("pred-" + uuid.uuid4().hex[:10], r["encounter_id"], model_version,
                      round(float(np.exp(lp) * smear - 1), 2), round(float(np.exp(lp + q10) - 1), 2),
                      round(float(np.exp(lp + q90) - 1), 2), time.time()))


if __name__ == "__main__":
    st = build()
    n = st.db.execute("SELECT COUNT(*) FROM beds").fetchone()[0]
    print(f"bedflow.db ready: {n} beds in {', '.join(DEMO_HOSPITALS)}; boards match the clean event history")
