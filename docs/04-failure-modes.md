# Failure modes

What can go wrong, how we would know, what it means for patients and staff, and what the design does about it. Reviewed at every design review (see the Architecture Practice Kit).

| # | Failure | Detection | Patient / staff impact | Design response |
|---|---|---|---|---|
| F1 | Duplicate ADT messages (interface retries, replays) | `duplicates_dropped` counter; idempotency test suite | Without protection: a bed counted twice, census wrong | Dedupe on `event_id` (ADR 0002). Duplicates acknowledged and counted, never reapplied |
| F2 | Out-of-order events (discharge before the transfer that preceded it) | `stale_ignored` counter; shuffled-replay test | Without protection: discharged patient shown in a bed; occupied bed shown empty | Per-bed versions from `source_seq`; late events go to history, never move a bed backwards |
| F3 | Interface outage, then a 2-hour backlog replay | Consumer lag and queue depth alerts; SLO burn alert | Board falls behind during the surge; supervisors double-book | Bounded queues and flow control (ADR 0004); board shows "updated N min ago"; partitions isolate hospitals |
| F4 | One hospital's feed stops silently | Per-hospital heartbeat: no events in 30 min during daytime | That hospital's board quietly goes stale | Freshness per hospital on the board and in the network dashboard; page the interface team |
| F5 | Processor crash mid-transfer (source bed vacated, destination not occupied) | Transaction failure metric; reconciliation | A patient appears in no bed | Transfers apply both beds in one transaction; message not acked until commit, so it is redelivered |
| F6 | Bad mapping at a hospital's edge adapter (wrong unit codes) | Schema validation errors; unknown `bed_id` counter; certification suite | Events rejected or applied to the wrong bed | Validate at the edge; dead-letter topic with alert; onboarding certification before go-live |
| F7 | Agent recommends an unsafe bed (hallucination or prompt injection) | Server-side validation rejects; `proposal_rejected_by_validator` counter | Wrong isolation or level of care | Rules re-checked server-side at current bed version (ADR 0005); agent has no assign tool (ADR 0006); nurse approves |
| F8 | Agent or model endpoint down or slow | Tool-call error rate; proposal latency | Placement slows down | Deterministic scorer produces the ranking; workflow never depends on the model |
| F9 | Recommendation goes stale before approval (bed taken meanwhile) | Approval-time re-check fails | Nurse approves a bed that is no longer free | Approval re-runs eligibility at the current bed version; stale proposals expire after 20 minutes |
| F10 | Length-of-stay model drifts or is wrong for a group | Drift and calibration-by-service-line monitors | Poor bed choice for that group (e.g., long-stay patients in short-stay beds) | Advisory only; segment calibration alert; retrain with champion/challenger (ADR 0007) |
| F11 | PHI leaks into events, logs or prompts | Schema forbids identifiers; DLP scan on samples; log payload exclusion | Privacy breach | Pseudonymized tokens at the edge (ADR 0009); payloads excluded from logs |
| F12 | Hot partition (one very large hospital) | Per-partition lag | That hospital's latency rises | Measured in load test; split by unit if needed (safe because of per-bed versions) |
| F13 | Analytics (BigQuery) falls behind | Subscription backlog | Dashboards lag; board unaffected | Separate subscription; clinical path never waits on analytics |
