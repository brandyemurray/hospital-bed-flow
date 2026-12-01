# Results

Everything here is reproducible from the repo (`make test`, `make loadtest`, `make ml`). All data is
synthetic. Numbers are from the run committed in `loadtest/results.json` and `ml/results.json`.

## 1. Correctness: duplicates and reordering don't change the board

The simulator produces a valid event history for each hospital, then "chaos" does what real
integrations do: 5% immediate redeliveries, 1% very late redeliveries, and local reordering.

| Check | Result |
|---|---|
| 60 hospital/seed combinations, 48 hours each, chaotic stream vs. clean stream | **Identical boards** (`tests/test_idempotency.py`) |
| Same stream fully reversed, doubled, and randomly shuffled | Identical boards |
| The naive approach (apply in arrival order, no dedupe, no versions) on the same chaos | **Wrong beds** in every run |
| Full network under load: 128,281 events, 38,775 beds, 7,297 duplicates, 16,434 late events | **0 beds wrong** after the run |

## 2. Load and backpressure

Network-wide volume is about **42,800 bed events a day (0.5 per second)** and about 547,000 ADT
events per 28 days. The load test pushes thousands of times past that to find the ceiling.
Setup: 16 workers, at most 500 messages in memory per worker, and a simulated 4 ms store write
(standing in for a Firestore transaction).

![Throughput and latency vs offered load](images/loadtest-ramp.png)

| Offered | Processed | p50 | p99 | Backlog when publishing stopped |
|---|---|---|---|---|
| 500/s | 460/s | 5 ms | 9 ms | 0 |
| 1,000/s | 942/s | 5 ms | 14 ms | 0 |
| 2,000/s | 1,877/s | 6 ms | 21 ms | 0 |
| 3,000/s | 2,731/s | 15 ms | 1.7 s | 342 |
| 4,000/s | 3,159/s | 0.7 s | 5.4 s | 4,842 |
| 6,000/s | 3,226/s | 3.8 s | 13.7 s | 25,094 |

**The ceiling is about 3,200 events/s with 16 workers.** Doubling to 32 workers raised it to
**5,350/s** (p99 3.0 s at 6,000/s offered). Throughput doesn't scale perfectly because hospitals
hash unevenly across workers and one hospital can only use one worker (ADR 0003).

### EHR downtime recovery

![Replay: backlog drains while worker memory stays capped](images/loadtest-replay.png)

| Scenario | Backlog released | Drained in | p99 | Within 5 s | Memory |
|---|---|---|---|---|---|
| Realistic: 4-hour network-wide EHR downtime | 7,126 events | ~2.5 s | 2.7 s | **100%** | ≤ 500 messages per worker |
| Extreme: 60,000 events on top of 1,000/s | 60,000 events | ~32 s | 23 s | 32% | ≤ 500 messages per worker (cap 8,000) |

What the extreme case shows: **latency rises, memory doesn't, nothing is dropped, and the board ends
correct.** The backlog waits in the topic (Pub/Sub's durable storage), not in the processor. That
replay would spend about 4.2x the monthly error budget, which is why the runbook replays large
backlogs hospital by hospital and scales workers first (`ops/slo.md`).

## 3. Placement safety

| Property | How it's enforced | Test |
|---|---|---|
| No ineligible bed is ever proposed | Rules re-checked server-side at the current bed version | `test_validator_rejects_ineligible_and_uncited` |
| Every claim is cited | Rule IDs, bed versions, prediction IDs required; stay-length claims need the prediction | same |
| No patient identifiers in reasons | Validator rejects token patterns | same |
| A bad model can't break the workflow | Two invalid model proposals, then the deterministic scorer | `test_bad_model_falls_back_to_deterministic` |
| The agent can't assign a bed | The MCP server exposes exactly five tools, none of which assign | `test_mcp_has_no_assign_or_approve_tool` |
| Approval uses current data | A bed taken after the proposal blocks approval (409) | `test_approval_rechecks_current_bed_state` |
| Rules R01–R08 behave as written | 12 rule cases | `test_rules` |

![Bed board with cited recommendations awaiting approval](images/bed-board-ui.png)

## 4. Length-of-stay model

Trained on 2025, evaluated on Jan–Sep 2026, monitored on Oct–Nov 2026
(`ml/validate_local.py`, mirrored in `ml/bqml/*.sql`).

| Jan–Sep 2026 holdout | Mean absolute error | Within 1 day | Long stays (>6 days) flagged |
|---|---|---|---|
| Baseline: median by service line and acuity | 2.87 days | 27.3% | 23.3% |
| Boosted trees | **2.79 days** | 24.6% | **60.5%** |

Honest reading: length of stay is noisy, and the model's average error is only about 3% better
than the baseline. Its real value for placement is **catching long stays**: it flags 60% of them
versus 23% for the baseline, which is what the ranking uses.

**Monitoring caught a segment shift that overall numbers hid.** In Oct–Nov 2026, respiratory season
arrived early. Input drift was negligible (every PSI below 0.003) and overall predicted vs. actual
was close (5.80 vs. 5.99 days), but pulmonary stays were under-predicted by **1.07 days**, past the
0.75-day alert threshold.

![Calibration by service line](images/los-calibration.png)

## What's tested where

| Component | Tested here | Needs a cloud environment |
|---|---|---|
| Event semantics, idempotency, ordering | Yes (in-memory and SQLite stores) | |
| Processor, flow control, backpressure | Yes (in-process topic) | Pub/Sub adapter (`bedflow/bus.py`, `bedflow/worker.py`) |
| Firestore store | Written to the same contract | Not yet run against Firestore or its emulator |
| Placement agent, tools, MCP server | Yes | LLM path runs when `ANTHROPIC_API_KEY` is set; not exercised in these results |
| Length-of-stay lifecycle | Yes (scikit-learn mirror) | BigQuery ML SQL not yet run |
| SLO and alerts | Histogram and definitions | Cloud Monitoring SLO (`ops/slo-board-latency.json`) |
