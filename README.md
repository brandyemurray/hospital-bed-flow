# Bed Flow: design-first, event-driven bed management

A reference design and working build for a fictional network of **180 hospitals and 38,775 beds**:
a bed board that stays correct when hospital feeds send duplicates, out-of-order events and
two-hour backlogs, and a placement agent whose recommendations a charge nurse approves.

> All data is synthetic. No real patients, hospitals or outcomes.

![Container view](docs/c4/containers.png)

## Why it exists

When the ED admits a patient, someone has to find a bed, usually from a board that lags the truth.
Admit/transfer/discharge (ADT) messages arrive in bursts, duplicated and out of order, so boards show
discharged patients in beds and occupied beds as empty. Placement means checking isolation,
telemetry, level of care and roommates across several screens. ([Product brief](docs/01-prd.md))

## What's in it

| | |
|---|---|
| **Design** | [Brief](docs/01-prd.md) · [arc42 architecture](docs/02-architecture.md) · [C4 model (Structurizr DSL)](docs/c4/workspace.dsl) · [9 ADRs](docs/adr/) · [event and proposal schemas](schemas/) · [MCP tool specs](docs/03-agent-tools.md) · [failure modes](docs/04-failure-modes.md) · [SLOs](ops/slo.md) |
| **Pipeline** | Canonical events, idempotent and order-safe apply with per-bed versions, partitioned by hospital, flow-controlled ([`bedflow/`](bedflow/)) |
| **Placement agent** | Rules R01–R08 decide eligibility; AI (or a deterministic scorer) ranks and explains with citations; the nurse approves ([`agent/`](agent/)) |
| **Length-of-stay model** | BigQuery ML train, register (Vertex AI), predict, drift and segment calibration ([`ml/bqml/`](ml/bqml/)), mirrored locally ([`ml/validate_local.py`](ml/validate_local.py)) |
| **Observability** | OpenTelemetry traces and metrics; SLI "event published → board updated"; 99% within 5 s; error budget policy |
| **Google Cloud** | Pub/Sub (ordering, DLQ, BigQuery subscription), Cloud Run, Firestore, BigQuery ML ([`deploy/`](deploy/)) |
| **Architecture Practice Kit** | [Design review checklist](practice-kit/design-review-checklist.md) · [ADR template](practice-kit/adr-template.md) · [Agent-ready design standard](practice-kit/agent-ready-design-standard.md) |

## Results ([details](docs/05-results.md))

- **Correct under chaos:** 128,281 events with 7,297 duplicates and 16,434 late arrivals left **0 of 38,775 beds wrong**. The naive approach got beds wrong in every test run.
- **Capacity:** about **3,200 events/s** with 16 workers and **5,350/s** with 32, against a normal network load of 0.5/s. p99 stays under 25 ms up to 2,000/s.
- **Backpressure:** a 60,000-event replay drained in about 32 s with worker memory capped at 500 messages each; nothing dropped. A realistic 4-hour EHR downtime replay drained in ~2.5 s, 100% within the SLO.
- **Safety:** the validator rejects ineligible beds, uncited claims and identifiers; a misbehaving model falls back to the deterministic scorer; the agent's MCP server has no tool that can assign a bed; approval re-checks the bed's current state.
- **Model monitoring:** input drift stayed negligible while pulmonary stays were under-predicted by 1.07 days. Only the per-service-line calibration check caught it.

![Bed board with recommendations awaiting approval](docs/images/bed-board-ui.png)

## Run it

```bash
pip install -r requirements.txt
make test        # 82 tests: idempotency, rules, validator, approval, MCP boundary
make serve       # seeds bedflow.db, then http://localhost:8000
make loadtest    # ~4 minutes; writes loadtest/results.json and charts
make ml          # length-of-stay lifecycle
make mcp         # placement tools over MCP (stdio)
```

Set `ANTHROPIC_API_KEY` to have Claude rank and explain eligible beds; without it, the deterministic
scorer does. In production the model call goes to a BAA-covered endpoint (ADR 0009).

## What's tested where

The event semantics, processor, placement safety and model lifecycle all run and are tested here.
The Google Cloud adapters (Pub/Sub subscriber, Firestore store, BigQuery ML SQL, Cloud Monitoring
SLO) are written to the same contracts but **not yet run against live services**; see
[the table in the results](docs/05-results.md#whats-tested-where).

---
Built by [Brandy Murray](https://brandyemurray.github.io) · Week 3 of a weekly build series
