-- Encounter history (pseudonymized) that the length-of-stay model trains on.
-- Loaded from the bed-events BigQuery subscription plus the EHR discharge extract. Synthetic in this repo.
CREATE SCHEMA IF NOT EXISTS bedflow OPTIONS (location = 'US');

CREATE TABLE IF NOT EXISTS bedflow.encounters (
  encounter_id      STRING NOT NULL,   -- keyed-hash token (ADR 0009)
  admit_date        DATE,
  service_line      STRING,
  acuity            STRING,
  age_band          STRING,
  admit_source      STRING,
  prior_admits_12m  INT64,
  isolation         STRING,
  weekday           INT64,
  admit_hour        INT64,
  hospital_size     STRING,
  los_days          FLOAT64            -- label; NULL until discharge
)
PARTITION BY admit_date
CLUSTER BY service_line;

-- Encounters waiting for a bed, with the same admission-time features (synced from the bed board).
CREATE TABLE IF NOT EXISTS bedflow.bed_requests (
  encounter_id STRING NOT NULL, hospital_id STRING, status STRING, waiting_since TIMESTAMP,
  service_line STRING, acuity STRING, age_band STRING, admit_source STRING, prior_admits_12m INT64,
  isolation STRING, weekday INT64, admit_hour INT64, hospital_size STRING
);

CREATE TABLE IF NOT EXISTS bedflow.los_predictions (
  prediction_id STRING, encounter_id STRING, model_version STRING,
  predicted_days FLOAT64, p10_days FLOAT64, p90_days FLOAT64, scored_at TIMESTAMP
)
PARTITION BY DATE(scored_at);
