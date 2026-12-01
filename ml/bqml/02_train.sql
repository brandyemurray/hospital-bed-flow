-- Train v1 on 2025 and register it in Vertex AI Model Registry in the same statement.
CREATE OR REPLACE MODEL bedflow.los_model
OPTIONS (
  model_type = 'BOOSTED_TREE_REGRESSOR',
  input_label_cols = ['log_los'],
  max_iterations = 300,
  learn_rate = 0.06,
  max_tree_depth = 6,
  early_stop = TRUE,
  data_split_method = 'NO_SPLIT',            -- the time-based holdout is evaluated separately
  model_registry = 'VERTEX_AI',
  vertex_ai_model_id = 'bedflow-length-of-stay',
  vertex_ai_model_version_aliases = ['v1', 'challenger']
) AS
SELECT service_line, acuity, age_band, admit_source, prior_admits_12m, isolation,
       weekday, admit_hour, hospital_size,
       LN(1 + los_days) AS log_los
FROM bedflow.encounters
WHERE admit_date < '2026-01-01' AND los_days IS NOT NULL;

-- Smearing factor: log-target models predict the median; this rescales to the mean so
-- "predicted vs actual" calibration checks are fair. Stored next to the model version.
CREATE OR REPLACE TABLE bedflow.los_model_meta AS
SELECT 'v1' AS model_version,
       AVG(EXP(log_los - predicted_log_los)) AS smearing_factor
FROM ML.PREDICT(MODEL bedflow.los_model,
  (SELECT *, LN(1 + los_days) AS log_los FROM bedflow.encounters
   WHERE admit_date < '2026-01-01' AND los_days IS NOT NULL));
