-- Scheduled query, every 15 minutes: score encounters waiting for a bed.
-- The placement tool predict_length_of_stay reads the latest row per encounter.
INSERT INTO bedflow.los_predictions (prediction_id, encounter_id, model_version, predicted_days, p10_days, p90_days, scored_at)
SELECT
  GENERATE_UUID(),
  p.encounter_id,
  m.model_version,
  (1 + EXP(p.predicted_log_los) - 1) * m.smearing_factor - 1,
  EXP(p.predicted_log_los + r.q10) - 1,
  EXP(p.predicted_log_los + r.q90) - 1,
  CURRENT_TIMESTAMP()
FROM ML.PREDICT(MODEL bedflow.los_model,
  (SELECT * FROM bedflow.bed_requests WHERE status = 'WAITING')) p
CROSS JOIN bedflow.los_model_meta m
CROSS JOIN bedflow.los_residual_band r;
