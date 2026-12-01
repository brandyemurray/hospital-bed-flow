"""Synthetic inpatient encounters for the length-of-stay model (all fictional).

Features are what is known at the moment of admission. A respiratory season (Dec-Feb) lengthens
pulmonary stays, which is the kind of segment shift the monitoring is built to catch.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SERVICE_BASE = {"MEDICINE": 4.2, "SURGERY": 4.8, "CARDIAC": 4.0, "ORTHO": 3.4, "NEURO": 5.2, "ONC": 6.1, "PULM": 4.9}
ACUITY_MULT = {"MED_SURG": 1.0, "STEPDOWN": 1.25, "ICU": 1.7}
AGE_MULT = {"18-39": 0.75, "40-64": 0.95, "65-79": 1.15, "80+": 1.35}
SOURCE_MULT = {"ED": 1.0, "SCHEDULED": 0.8, "TRANSFER_IN": 1.3}
FEATURES = ["service_line", "acuity", "age_band", "admit_source", "prior_admits_12m", "isolation",
            "weekday", "admit_hour", "hospital_size"]


def generate(n: int = 120_000, seed: int = 21, start: str = "2025-01-01", end: str = "2026-11-30") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    admit_day = rng.choice(days, size=n)
    df = pd.DataFrame({
        "encounter_id": [f"E-{i:012x}" for i in rng.integers(0, 2**47, size=n)],
        "admit_date": admit_day,
        "service_line": rng.choice(list(SERVICE_BASE), size=n, p=[0.30, 0.18, 0.14, 0.09, 0.08, 0.08, 0.13]),
        "acuity": rng.choice(list(ACUITY_MULT), size=n, p=[0.75, 0.15, 0.10]),
        "age_band": rng.choice(list(AGE_MULT), size=n, p=[0.18, 0.37, 0.28, 0.17]),
        "admit_source": rng.choice(list(SOURCE_MULT), size=n, p=[0.68, 0.24, 0.08]),
        "prior_admits_12m": rng.poisson(0.6, size=n),
        "isolation": rng.choice(["NONE", "CONTACT", "DROPLET", "AIRBORNE"], size=n, p=[0.82, 0.12, 0.05, 0.01]),
        "admit_hour": rng.integers(0, 24, size=n),
        "hospital_size": rng.choice(["COMMUNITY", "REGIONAL", "REFERRAL"], size=n, p=[0.5, 0.35, 0.15]),
    })
    df["weekday"] = df["admit_date"].dt.dayofweek
    mu = (df["service_line"].map(SERVICE_BASE) * df["acuity"].map(ACUITY_MULT) * df["age_band"].map(AGE_MULT)
          * df["admit_source"].map(SOURCE_MULT) * (1 + 0.08 * df["prior_admits_12m"].clip(0, 5))
          * np.where(df["isolation"] != "NONE", 1.25, 1.0)
          * np.where(df["weekday"].isin([4, 5]), 1.08, 1.0)          # Friday/Saturday admits wait out the weekend
          * np.where(df["hospital_size"] == "REFERRAL", 1.12, 1.0))
    month = df["admit_date"].dt.month
    resp = df["service_line"].eq("PULM") & month.isin([12, 1, 2])
    mu = mu * np.where(resp, 1.35, 1.0)
    # The 2026-27 season starts early and harder (Nov 2026): the shift monitoring must catch.
    late = df["service_line"].eq("PULM") & (df["admit_date"] >= "2026-11-01")
    mu = mu * np.where(late, 1.45, 1.0)
    df["los_days"] = np.round(np.clip(rng.lognormal(np.log(mu) - 0.18, 0.6), 0.3, 60), 2)
    return df.sort_values("admit_date").reset_index(drop=True)
