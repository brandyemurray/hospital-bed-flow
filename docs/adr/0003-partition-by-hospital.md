# ADR 0003: Partition by hospital

**Status:** Accepted · **Date:** 2026-12-01

## Context
Placement decisions are made within a hospital. Load is uneven: a few large hospitals generate most events, and a replay after an outage hits one hospital at a time.

## Decision
`hospital_id` is the Pub/Sub ordering key and the processing partition. Processor workers own partitions by consistent hashing of `hospital_id`, so one hospital's events are applied by one worker in sequence, and hospitals proceed in parallel.

## Consequences
- One hospital's replay cannot block the other 179 (no head-of-line blocking across hospitals).
- The hottest hospital bounds the per-partition throughput. Measured in the load test; if a single hospital ever needs more, split its partition by unit, since bed versions (ADR 0002) already make that safe.
- Cross-hospital views (network dashboards) read from BigQuery, not from the processor.
