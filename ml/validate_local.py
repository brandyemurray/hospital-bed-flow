"""Local stand-in for the BigQuery ML lifecycle in ml/bqml/, so every number in the write-up is reproducible.

Same steps as the SQL: train on 2025, evaluate on Jan-Sep 2026 against a baseline, then monitor
Oct-Nov 2026 for input drift and calibration by service line.

    python -m ml.validate_local     # writes ml/results.json and docs/images/los-*.png
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .los_data import FEATURES, generate

ROOT = Path(__file__).parents[1]
CAT = ["service_line", "acuity", "age_band", "admit_source", "isolation", "hospital_size"]


def prep(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].copy()
    for c in CAT:
        X[c] = X[c].astype("category")
    return X


def psi(a: pd.Series, b: pd.Series) -> float:
    pa, pb = a.value_counts(normalize=True), b.value_counts(normalize=True)
    idx = pa.index.union(pb.index)
    pa, pb = pa.reindex(idx, fill_value=1e-4), pb.reindex(idx, fill_value=1e-4)
    return float(((pb - pa) * np.log(pb / pa)).sum())


def main() -> dict:
    df = generate()
    train = df[df.admit_date < "2026-01-01"]
    hold = df[(df.admit_date >= "2026-01-01") & (df.admit_date < "2026-10-01")]
    recent = df[df.admit_date >= "2026-10-01"]

    model = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.06, max_depth=6,
                                          categorical_features="from_dtype", random_state=7)
    model.fit(prep(train), np.log1p(train.los_days))
    # Log-target models predict the median; Duan's smearing factor rescales them to the mean,
    # so "predicted vs actual" calibration is fair. 03_evaluate.sql computes the same factor.
    smear = float(np.mean(np.exp(np.log1p(train.los_days) - model.predict(prep(train)))))
    predict = lambda d: (1 + np.expm1(model.predict(prep(d)))) * smear - 1

    base = train.groupby(["service_line", "acuity"]).los_days.median()
    baseline = lambda d: d.set_index(["service_line", "acuity"]).index.map(base).to_numpy()

    def metrics(d, pred):
        err = np.abs(pred - d.los_days.to_numpy())
        return {"mae_days": round(float(err.mean()), 3), "within_1_day_pct": round(float((err <= 1).mean() * 100), 1),
                "long_stay_recall_pct": round(float(((pred > 6) & (d.los_days > 6)).sum() / (d.los_days > 6).sum() * 100), 1)}

    res = {"smearing_factor": round(smear, 4), "rows": {"train": len(train), "holdout": len(hold), "recent": len(recent)},
           "holdout": {"model": metrics(hold, predict(hold)), "baseline_median_by_service_acuity": metrics(hold, baseline(hold))}}

    # interval band from holdout residual quantiles (what 04_predict.sql does with a lookup table)
    r = np.log1p(hold.los_days.to_numpy()) - np.log1p(predict(hold))
    q10, q90 = np.quantile(r, [0.1, 0.9])
    res["interval_log_residual"] = {"q10": round(float(q10), 3), "q90": round(float(q90), 3)}

    # monitoring: calibration by service line, holdout vs recent
    def calib(d):
        p = predict(d)
        g = d.assign(pred=p).groupby("service_line").agg(n=("los_days", "size"), actual=("los_days", "mean"),
                                                         predicted=("pred", "mean"))
        g["gap_days"] = g.predicted - g.actual
        return g.round(2)
    ch, cr = calib(hold), calib(recent)
    res["calibration_holdout"] = ch.reset_index().to_dict("records")
    res["calibration_recent"] = cr.reset_index().to_dict("records")
    res["overall_recent"] = metrics(recent, predict(recent)) | {
        "mean_actual": round(float(recent.los_days.mean()), 2), "mean_predicted": round(float(predict(recent).mean()), 2)}
    res["input_drift_psi_recent_vs_train"] = {c: round(psi(train[c], recent[c]), 4) for c in CAT + ["weekday"]}
    worst = cr.gap_days.abs().idxmax()
    res["alert"] = {"segment": worst, "gap_days": float(cr.loc[worst, "gap_days"]),
                    "threshold_days": 0.75, "fired": bool(abs(cr.loc[worst, "gap_days"]) > 0.75)}
    (ROOT / "ml/results.json").write_text(json.dumps(res, indent=1, default=str))
    chart(ch, cr)
    print(json.dumps({k: res[k] for k in ("holdout", "overall_recent", "alert")}, indent=1))
    return res


def chart(ch, cr):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, MUTED, TEAL, CORAL, RULE = "#15292E", "#55686C", "#2B6270", "#DE5C63", "#C9DAD6"
    plt.rcParams.update({"font.size": 12, "axes.edgecolor": RULE, "xtick.color": MUTED, "ytick.color": MUTED})
    fig, ax = plt.subplots(figsize=(12, 5))
    x = np.arange(len(ch)); w = 0.38
    ax.bar(x - w / 2, ch.gap_days, w, color=TEAL, label="Jan-Sep 2026 (holdout)")
    colors = [CORAL if abs(v) > 0.75 else "#9AA9AC" for v in cr.gap_days]
    ax.bar(x + w / 2, cr.gap_days, w, color=colors, label="Oct-Nov 2026 (recent)")
    ax.axhline(0, color=INK, lw=1)
    for y in (0.75, -0.75):
        ax.axhline(y, color=CORAL, lw=1, ls=":")
    ax.set_xticks(x, [s.title() for s in ch.index])
    ax.set_ylabel("Predicted minus actual (days)", color=MUTED)
    ax.set_title("Length of stay: calibration by service line. Pulmonary drifts as respiratory season starts early",
                 loc="left", color=INK, fontweight="bold", fontsize=13)
    ax.legend(frameon=False); ax.grid(axis="y", color=RULE, lw=0.6)
    [ax.spines[s].set_visible(False) for s in ("top", "right")]
    fig.tight_layout(); out = ROOT / "docs/images"; out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "los-calibration.png", dpi=110, facecolor="white")


if __name__ == "__main__":
    main()
