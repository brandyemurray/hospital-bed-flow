"""The fictional Riverbend Health network: 180 hospitals, their units and beds.

Deterministic for a given seed, so tests, the demo and the load test all see the
same hospitals. All synthetic.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

SPECIALTIES = ["MEDICINE", "SURGERY", "CARDIAC", "ORTHO", "NEURO", "ONC", "PULM"]


@dataclass(frozen=True)
class Bed:
    bed_id: str
    hospital_id: str
    unit_id: str
    unit_type: str          # ICU | STEPDOWN | MED_SURG
    unit_specialty: str     # one of SPECIALTIES (ICU/STEPDOWN units carry the hospital's lead specialty)
    room_type: str          # PRIVATE | SEMI
    negative_pressure: bool
    telemetry: bool
    room_id: str


@dataclass
class Hospital:
    hospital_id: str
    name: str
    beds: list[Bed] = field(default_factory=list)


def _unit_plan(n_beds: int, rng: random.Random) -> list[tuple[str, str, str, int]]:
    """Return (unit_id, unit_type, specialty, beds) tuples that add up to about n_beds."""
    plan = []
    icu = max(8, round(n_beds * 0.10))
    step = max(8, round(n_beds * 0.15))
    plan.append(("ICU1", "ICU", "MEDICINE", icu))
    plan.append(("SDU", "STEPDOWN", "CARDIAC", step))
    remaining = n_beds - icu - step
    floors = max(2, round(remaining / 32))
    specs = ["MEDICINE", "SURGERY"] + rng.sample(SPECIALTIES[2:], k=min(len(SPECIALTIES) - 2, max(0, floors - 2)))
    while len(specs) < floors:
        specs.append(rng.choice(["MEDICINE", "SURGERY"]))
    per = remaining // floors
    for i, spec in enumerate(specs):
        unit_id = f"{(i // 2) + 3}{'W' if i % 2 == 0 else 'E'}"
        size = per + (remaining - per * floors if i == floors - 1 else 0)
        plan.append((unit_id, "MED_SURG", spec, size))
    return plan


def build_network(n_hospitals: int = 180, seed: int = 7) -> dict[str, Hospital]:
    rng = random.Random(seed)
    hospitals: dict[str, Hospital] = {}
    towns = ["Cedar", "Riverbend", "Pine", "Lakeside", "Summit", "Valley", "Harbor", "Prairie", "Mesa", "Brook"]
    for h in range(1, n_hospitals + 1):
        hid = f"H{h:03d}"
        # Skewed sizes: many community hospitals, a few large referral centers. ~38,000 beds total.
        n_beds = int(min(720, max(60, rng.lognormvariate(5.29, 0.45))))
        hosp = Hospital(hid, f"{rng.choice(towns)} {rng.choice(['Medical Center', 'Regional', 'General', 'Hospital'])}")
        neg_left = max(2, n_beds // 80)
        for unit_id, unit_type, spec, size in _unit_plan(n_beds, rng):
            telemetry_unit = unit_type in ("ICU", "STEPDOWN") or spec in ("CARDIAC", "PULM")
            semi_share = 0.0 if unit_type != "MED_SURG" else 0.3
            room_no, placed = 1, 0
            while placed < size:
                semi = rng.random() < semi_share and size - placed >= 2
                neg = (not semi) and neg_left > 0 and (unit_type == "ICU" or rng.random() < 0.04)
                if neg:
                    neg_left -= 1
                suffixes = ["A", "B"] if semi else [""]
                for sfx in suffixes:
                    hosp.beds.append(Bed(
                        bed_id=f"{hid}-{unit_id}-{room_no:02d}{sfx}", hospital_id=hid, unit_id=unit_id,
                        unit_type=unit_type, unit_specialty=spec, room_type="SEMI" if semi else "PRIVATE",
                        negative_pressure=neg, telemetry=telemetry_unit, room_id=f"{hid}-{unit_id}-{room_no:02d}",
                    ))
                    placed += 1
                room_no += 1
        hospitals[hid] = hosp
    return hospitals


def all_beds(network: dict[str, Hospital]) -> dict[str, Bed]:
    return {b.bed_id: b for h in network.values() for b in h.beds}


if __name__ == "__main__":
    net = build_network()
    beds = all_beds(net)
    sizes = sorted(len(h.beds) for h in net.values())
    print(f"{len(net)} hospitals, {len(beds):,} beds; smallest {sizes[0]}, median {sizes[len(sizes)//2]}, largest {sizes[-1]}")
