# ADR 0007: Length-of-stay model in BigQuery ML, advisory only

**Status:** Accepted · **Date:** 2026-12-01

## Context
Knowing that a patient is likely to stay 1 day versus 6 helps choose a bed (for example, keep short-stay patients near the ED-facing units, and avoid placing a long-stay patient in a bed reserved for scheduled surgical admissions). The historical encounter data already lands in BigQuery.

## Decision
- Train a boosted-tree regressor in **BigQuery ML** on encounter features available at admission (age band, service line, acuity, admission source, prior admissions in 12 months, isolation, weekday, hour). Target: length of stay in days (log-transformed).
- Register each version in the **Vertex AI Model Registry** from the `CREATE MODEL` statement; serve batch predictions with `ML.PREDICT` every 15 minutes for new admissions and on demand through the agent tool.
- Beat a baseline first: median length of stay by service line and acuity.
- Monitor drift on inputs and **calibration by service line**, not just overall error.
- The prediction is **one input to ranking**, shown to the nurse with its uncertainty band. It never decides eligibility.

## Consequences
- No separate ML serving infrastructure; models live next to the data.
- Segment monitoring catches the failure mode seen in the clinic no-show project (overall metrics fine while one group is mispredicted).
