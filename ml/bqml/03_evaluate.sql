-- Beat a baseline first: median stay by service line and acuity, learned on the same training window.
WITH baseline AS (
  SELECT service_line, acuity, APPROX_QUANTILES(los_days, 2)[OFFSET(1)] AS base_days
  FROM bedflow.encounters
  WHERE admit_date < '2026-01-01' AND los_days IS NOT NULL
  GROUP BY 1, 2
),
holdout AS (
  SELECT * FROM bedflow.encounters
  WHERE admit_date BETWEEN '2026-01-01' AND '2026-09-30' AND los_days IS NOT NULL
),
scored AS (
  SELECT p.*, (1 + EXP(p.predicted_log_los) - 1) * m.smearing_factor - 1 AS pred_days
  FROM ML.PREDICT(MODEL bedflow.los_model, (SELECT * FROM holdout)) p
  CROSS JOIN bedflow.los_model_meta m
)
SELECT
  'model' AS method,
  AVG(ABS(pred_days - los_days)) AS mae_days,
  COUNTIF(ABS(pred_days - los_days) <= 1) / COUNT(*) AS within_1_day,
  SAFE_DIVIDE(COUNTIF(pred_days > 6 AND los_days > 6), COUNTIF(los_days > 6)) AS long_stay_recall
FROM scored
UNION ALL
SELECT
  'baseline',
  AVG(ABS(b.base_days - h.los_days)),
  COUNTIF(ABS(b.base_days - h.los_days) <= 1) / COUNT(*),
  SAFE_DIVIDE(COUNTIF(b.base_days > 6 AND h.los_days > 6), COUNTIF(h.los_days > 6))
FROM holdout h JOIN baseline b USING (service_line, acuity);

-- Interval band from holdout residuals (used for p10/p90 in predictions).
CREATE OR REPLACE TABLE bedflow.los_residual_band AS
SELECT APPROX_QUANTILES(LN(1 + los_days) - predicted_log_los, 10)[OFFSET(1)] AS q10,
       APPROX_QUANTILES(LN(1 + los_days) - predicted_log_los, 10)[OFFSET(9)] AS q90
FROM ML.PREDICT(MODEL bedflow.los_model,
  (SELECT * FROM bedflow.encounters WHERE admit_date BETWEEN '2026-01-01' AND '2026-09-30' AND los_days IS NOT NULL));
