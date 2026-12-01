"""Synthetic ADT + EVS event streams, standing in for 180 edge adapters.

`clean_stream` produces a valid, in-order event history per hospital (the truth).
`chaos` then does what real integrations do: redeliver some events (sometimes much
later) and shuffle arrival order. Applying the chaotic stream must give the same
board as the clean one (tests/test_idempotency.py).
"""
from __future__ import annotations

import hashlib
import heapq
import random
from dataclasses import dataclass

from .core import Event
from .network import Bed, Hospital

SERVICE_BY_SPECIALTY = {"MEDICINE": "MEDICINE", "SURGERY": "SURGERY", "CARDIAC": "CARDIAC", "ORTHO": "ORTHO",
                        "NEURO": "NEURO", "ONC": "ONC", "PULM": "PULM"}


def token(kind: str, n: int) -> str:
    """Keyed-hash style pseudonym (ADR 0009). Deterministic here; HMAC with a managed key in production."""
    return f"{kind}-" + hashlib.sha256(f"riverbend-demo-key:{kind}:{n}".encode()).hexdigest()[:12]


def patient_attributes(rng: random.Random, unit_type: str | None = None) -> dict:
    acuity = unit_type or rng.choices(["ICU", "STEPDOWN", "MED_SURG"], [0.10, 0.15, 0.75])[0]
    iso = rng.choices(["NONE", "CONTACT", "DROPLET", "AIRBORNE"], [0.82, 0.12, 0.05, 0.01])[0]
    return {
        "acuity": acuity,
        "isolation": iso,
        "telemetry": acuity != "MED_SURG" or rng.random() < 0.25,
        "sex_for_room": rng.choices(["F", "M", "X"], [0.5, 0.49, 0.01])[0],
        "service_line": rng.choice(list(SERVICE_BY_SPECIALTY)),
    }


@dataclass
class _Occ:
    encounter: str
    patient: str
    attrs: dict


def clean_stream(hosp: Hospital, hours: float, seed: int, start_ts: float = 1_796_000_000.0,
                 occupancy: float = 0.85, mean_los_days: float = 4.5) -> tuple[dict[str, tuple], list[Event]]:
    """A valid in-order event history for one hospital, plus the census it starts from.

    Returns (census, events). The census maps bed_id -> (status, encounter, patient, attributes) and is how
    the board is seeded at go-live (version 0); events carry source_seq 1..n.
    """
    rng = random.Random(seed)
    hid = hosp.hospital_id
    beds = {b.bed_id: b for b in hosp.beds}
    state: dict[str, str] = {b: "READY" for b in beds}
    occ: dict[str, _Occ] = {}
    enc_n = int(hid[1:]) * 10_000_000
    seq = 0
    events: list[Event] = []
    pending: list[tuple[float, int, str, str]] = []   # (time, tiebreak, kind, bed_id) for EVS follow-ups
    tie = 0

    def emit(t, etype, bed_id, from_bed=None, o: _Occ | None = None):
        nonlocal seq
        seq += 1
        b = beds[bed_id]
        events.append(Event(
            event_id=f"{hid}-{'EVS' if etype.startswith('BED_') else 'ADT'}-{seq:09d}", event_type=etype,
            hospital_id=hid, source_seq=seq, occurred_at=t, published_at=t, bed_id=bed_id, unit_id=b.unit_id,
            from_bed_id=from_bed, encounter_id=o.encounter if o else None, patient_token=o.patient if o else None,
            attributes=dict(o.attrs) if o else {}))

    # initial census is just state (the board is seeded from the EHR census at go-live)
    for bid, b in beds.items():
        if rng.random() < occupancy:
            enc_n += 1
            occ[bid] = _Occ(token("E", enc_n), token("P", enc_n), patient_attributes(rng, b.unit_type))
            state[bid] = "OCCUPIED"
    census = {bid: (("OCCUPIED", occ[bid].encounter, occ[bid].patient, dict(occ[bid].attrs)) if bid in occ
                    else ("READY", None, None, {})) for bid in beds}

    n_beds = len(beds)
    admits_per_hour = n_beds * occupancy / (mean_los_days * 24)
    rate = admits_per_hour * 2.6           # admits + discharges + transfers + cancels
    t, end = start_ts, start_ts + hours * 3600
    last_admit: tuple[str, float] | None = None
    last_discharge: tuple[str, _Occ, float] | None = None
    while True:
        t += rng.expovariate(rate / 3600)
        while pending and pending[0][0] <= t:
            pt, _, kind, bid = heapq.heappop(pending)
            if kind == "CLEANING" and state[bid] == "DIRTY":
                state[bid] = "CLEANING"; emit(pt, "BED_CLEANING", bid)
                tie += 1; heapq.heappush(pending, (pt + rng.uniform(25, 60) * 60, tie, "READY", bid))
            elif kind == "READY" and state[bid] == "CLEANING":
                state[bid] = "READY"; emit(pt, "BED_READY", bid)
            elif kind == "UNBLOCK" and state[bid] == "BLOCKED":
                state[bid] = "READY"; emit(pt, "BED_UNBLOCKED", bid)
        if t > end:
            break
        r = rng.random()
        ready = [b for b, s in state.items() if s == "READY"]
        occupied = [b for b, s in state.items() if s == "OCCUPIED"]
        if r < 0.38 and ready:                                     # admit
            bid = rng.choice(ready); enc_n += 1
            o = _Occ(token("E", enc_n), token("P", enc_n), patient_attributes(rng, beds[bid].unit_type))
            occ[bid] = o; state[bid] = "OCCUPIED"; emit(t, "ADMIT", bid, o=o); last_admit = (bid, t)
        elif r < 0.75 and occupied:                                # discharge
            bid = rng.choice(occupied); o = occ.pop(bid)
            state[bid] = "DIRTY"; emit(t, "DISCHARGE", bid, o=o); last_discharge = (bid, o, t)
            tie += 1; heapq.heappush(pending, (t + rng.uniform(10, 45) * 60, tie, "CLEANING", bid))
        elif r < 0.94 and occupied and ready:                      # transfer
            src = rng.choice(occupied); dst = rng.choice(ready); o = occ.pop(src)
            o.attrs = patient_attributes(rng, beds[dst].unit_type) | {"service_line": o.attrs["service_line"]}
            occ[dst] = o; state[src] = "DIRTY"; state[dst] = "OCCUPIED"
            emit(t, "TRANSFER", dst, from_bed=src, o=o)
            tie += 1; heapq.heappush(pending, (t + rng.uniform(10, 45) * 60, tie, "CLEANING", src))
        elif r < 0.965 and last_admit and t - last_admit[1] < 1800 and state[last_admit[0]] == "OCCUPIED":
            bid = last_admit[0]; occ.pop(bid); state[bid] = "READY"; emit(t, "CANCEL_ADMIT", bid); last_admit = None
        elif r < 0.98 and last_discharge and t - last_discharge[2] < 1800 and state[last_discharge[0]] == "DIRTY":
            bid, o, _ = last_discharge; occ[bid] = o; state[bid] = "OCCUPIED"
            emit(t, "CANCEL_DISCHARGE", bid, o=o); last_discharge = None
        elif ready:                                                # block a bed briefly (broken equipment)
            bid = rng.choice(ready); state[bid] = "BLOCKED"; emit(t, "BED_BLOCKED", bid)
            tie += 1; heapq.heappush(pending, (t + rng.uniform(1, 6) * 3600, tie, "UNBLOCK", bid))
    return census, events


def chaos(events: list[Event], seed: int, dup_rate: float = 0.05, late_dup_rate: float = 0.01,
          shuffle_window: int = 25) -> list[Event]:
    """Redeliver and reorder like a real integration: nearby retries, rare late redeliveries, local shuffles."""
    rng = random.Random(seed)
    out: list[Event] = []
    for ev in events:
        out.append(ev)
        if rng.random() < dup_rate:
            out.append(ev)                         # retry right away
    # local reordering: each event may move up to shuffle_window positions
    keyed = [(i + rng.uniform(0, shuffle_window), ev) for i, ev in enumerate(out)]
    keyed.sort(key=lambda x: x[0])
    out = [ev for _, ev in keyed]
    # rare very late redeliveries (e.g., a stuck consumer's lease expired an hour later)
    late = [ev for ev in events if rng.random() < late_dup_rate]
    for ev in late:
        out.insert(rng.randint(len(out) // 2, len(out)), ev)
    return out


def truth(events: list[Event], census: dict[str, tuple]) -> dict[str, tuple]:
    """Board you get by applying the clean, in-order stream to the census."""
    from .core import MemoryStore
    s = MemoryStore(census)
    s.seed(census)
    for ev in events:
        s.apply(ev, ev.published_at)
    return s.snapshot()
