-- 1) Input drift: recent admissions vs training data.
SELECT *
FROM ML.VALIDATE_DATA_DRIFT(
  (SELECT service_line, acuity, age_band, admit_source, isolation, hospital_size, weekday
   FROM bedflow.encounters WHERE admit_date < '2026-01-01'),
  (SELECT service_line, acuity, age_band, admit_source, isolation, hospital_size, weekday
   FROM bedflow.encounters WHERE admit_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 60 DAY)),
  STRUCT(0.1 AS categorical_default_threshold)
);

-- 2) Calibration by service line on discharged recent encounters. Overall error can look fine
--    while one group is mispredicted; this is the check that catches it.
CREATE OR REPLACE VIEW bedflow.los_calibration AS
WITH scored AS (
  SELECT p.service_line, p.los_days,
         (1 + EXP(p.predicted_log_los) - 1) * m.smearing_factor - 1 AS pred_days
  FROM ML.PREDICT(MODEL bedflow.los_model,
    (SELECT * FROM bedflow.encounters
     WHERE admit_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 60 DAY) AND los_days IS NOT NULL)) p
  CROSS JOIN bedflow.los_model_meta m
)
SELECT service_line, COUNT(*) AS n,
       ROUND(AVG(los_days), 2) AS actual_days, ROUND(AVG(pred_days), 2) AS predicted_days,
       ROUND(AVG(pred_days) - AVG(los_days), 2) AS gap_days,
       ABS(AVG(pred_days) - AVG(los_days)) > 0.75 AND COUNT(*) >= 300 AS alert
FROM scored GROUP BY service_line;

-- 3) Champion/challenger: retrain on data through last month, register as a new version, and
--    promote only if overall MAE does not get worse AND the alerting segment's gap shrinks
--    (rule written before the comparison, as in the clinic no-show project).
