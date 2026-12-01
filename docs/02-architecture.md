# Bed Flow architecture (arc42)

A condensed arc42 description. Diagrams come from `docs/c4/workspace.dsl` (Structurizr DSL); decisions are in `docs/adr/`.

## 1. Introduction and goals

Bed Flow keeps a trustworthy, real-time bed board for a fictional 180-hospital network and recommends bed placements that a nurse approves. The product brief is in [01-prd.md](01-prd.md).

**Top quality goals**

| Priority | Quality | Scenario |
|---|---|---|
| 1 | Correctness | Any mix of duplicate and out-of-order events produces the same board as the clean sequence. |
| 2 | Safety | No placement happens without a human approval; no ineligible bed is ever recommended. |
| 3 | Timeliness | 99% of ADT events update the board within 5 seconds (SLO). |
| 4 | Resilience | A multi-hospital backlog replay neither loses events nor exhausts memory; latency recovers. |
| 5 | Privacy | No direct patient identifiers on the bus, in logs or in model prompts. |

## 2. Constraints

- Sources are HL7 v2 ADT feeds from heterogeneous interface engines; we cannot change them.
- Google Cloud is the target platform (Pub/Sub, Cloud Run, Firestore, BigQuery, Vertex AI).
- PHI handling under HIPAA: minimum necessary, BAA-covered services only.
- Placement is a clinical workflow: humans remain accountable.

## 3. Context and scope

![System context](c4/context.png)

Inbound: ADT from each hospital's EHR interface engine; bed cleaning status from the EVS system. Outbound: approved placements as events for the EHR bed-request workflow; network metrics to BigQuery dashboards.

## 4. Solution strategy

| Goal | Approach |
|---|---|
| Correctness | Canonical events with stable IDs (ADR 0001); dedupe plus per-bed versions from the source sequence (ADR 0002) |
| Scale and isolation | Partition by hospital (ADR 0003) |
| Resilience | Durable bus, bounded queues and flow control; never drop clinical events (ADR 0004) |
| Safety | Rules decide eligibility, AI ranks and explains, a human approves (ADR 0005); least-privilege MCP tools with no approve tool (ADR 0006) |
| Better decisions | Length-of-stay model in BigQuery ML, advisory, monitored by segment (ADR 0007) |
| Timeliness made measurable | SLI/SLO and error budget policy (ADR 0008) |
| Privacy | Pseudonymize at the edge (ADR 0009) |

## 5. Building blocks

![Containers](c4/containers.png)

| Container | Responsibility | Code |
|---|---|---|
| Edge adapter | Map HL7/EVS to canonical events; pseudonymize; assign `event_id`, `source_seq` | `bedflow/simulator.py` stands in for 180 adapters |
| Event bus | Durable, at-least-once delivery; ordering key = hospital | `bedflow/bus.py` (local queue and Pub/Sub implementations) |
| Board processor | Validate, dedupe, version-checked apply, history, metrics | `bedflow/processor.py`, `bedflow/store.py` |
| Bed state store | Current state + version per bed, applied IDs, history, proposals | `bedflow/store.py` (SQLite locally; Firestore in GCP) |
| Bed board API + UI | Board, freshness, approval queue | `bedflow/api.py` |
| Placement tools (MCP) | Five typed tools; server-side validation | `agent/mcp_server.py`, `agent/tools.py` |
| Placement agent | Rank eligible beds and explain with citations; deterministic fallback | `agent/agent.py`, `agent/rules.py` |
| Length-of-stay model | Train, register, predict, monitor | `ml/bqml/*.sql`, `ml/validate_local.py` |
| Telemetry | Traces, metrics, SLO | `bedflow/telemetry.py`, `ops/slo.md` |

## 6. Runtime view

**Admit**
1. Interface engine sends A01. The edge adapter maps it, pseudonymizes, sets `event_id = H017-ADT-<MSH-10>` and `source_seq`, and publishes with ordering key `H017`.
2. The processor for partition H017 pulls the event (within its flow-control limit), validates it, and checks `event_id` against applied IDs.
3. In one transaction: if the bed's version is lower than `source_seq`, set the bed to OCCUPIED with the encounter's attributes and version = `source_seq`; record the event ID and history row.
4. Ack the message only after the commit. Record the board-latency histogram (`board_updated_at - published_at`) and a span linked to the publisher's trace.

**Transfer** applies the same version check to both the source and destination beds in one transaction; the source bed becomes DIRTY (EVS must clean it before it is READY).

**Duplicate or late event**: a known `event_id` is acked and counted (`duplicates_dropped`); an event whose `source_seq` is not newer than the bed's version is written to history and counted (`stale_ignored`), and the bed does not change.

**Backlog replay**: partitions fill to their bounds; consumers stop pulling; messages wait in Pub/Sub; latency rises, memory does not; the board shows its lag; lag drains as workers catch up.

**Placement**
1. Bed manager clicks "Find a bed" for an encounter. The API asks the agent.
2. The agent calls `get_patient_needs`, `get_bed_board`, `check_eligibility` and `predict_length_of_stay` through MCP.
3. It ranks only eligible beds and writes cited reasons; `propose_placement` re-validates server-side and stores a `PENDING_APPROVAL` proposal.
4. The charge nurse approves or rejects in the UI. Approval re-checks eligibility at the current bed version; if still valid, a placement event is published.

## 7. Deployment view (Google Cloud)

| Component | Service | Notes |
|---|---|---|
| Edge adapters | Cloud Run (one service, one revision per hospital mapping) or GKE near interface engines | MLLP listener via Cloud VPN / Interconnect |
| Topic `bed-events` | Pub/Sub, message ordering enabled | 7-day retention; DLQ `bed-events-dlq` after 5 attempts |
| Board processor | Cloud Run, min instances 2, CPU always allocated | Pull subscriptions with flow control |
| Bed state store | Firestore (Native) | Conditional writes in transactions |
| API + UI | Cloud Run behind IAP | Role-based access from the IdP |
| MCP server + agent | Cloud Run, internal ingress only | Service account with read on store, write on proposals only |
| Analytics | BigQuery subscription → `bedflow.events` | Partitioned by day, clustered by hospital |
| LOS model | BigQuery ML, registered to Vertex AI Model Registry | Scheduled query for batch predictions every 15 min |
| Telemetry | OpenTelemetry Collector (sidecar) → Cloud Trace, Cloud Monitoring | SLO defined in Cloud Monitoring |

Deployment scripts are in `deploy/`. Everything also runs locally with an in-memory bus and SQLite (`make demo`), or against the Pub/Sub emulator.

## 8. Crosscutting concepts

- **Idempotency and versioning:** described in ADR 0002; enforced in `store.apply_event`.
- **Privacy:** tokens only; schema forbids identifiers (`additionalProperties: false`); logs exclude payloads.
- **Observability:** every event carries W3C trace context in message attributes so one trace spans adapter → bus → processor → store. Metrics: `events_applied`, `duplicates_dropped`, `stale_ignored`, `board_latency_seconds` (histogram), `partition_queue_depth`, `consumer_lag_seconds`, `proposals_created`, `proposals_rejected_by_validator`.
- **Testing:** property-style replay tests (shuffle + duplicate), rule unit tests, proposal validator tests, load test.

## 9. Architecture decisions

| ADR | Decision |
|---|---|
| [0001](adr/0001-canonical-adt-events.md) | Normalize ADT to one canonical event at the edge |
| [0002](adr/0002-idempotency-and-ordering.md) | Idempotent, order-safe processing with per-bed versions |
| [0003](adr/0003-partition-by-hospital.md) | Partition by hospital |
| [0004](adr/0004-backpressure.md) | Backpressure, never drop clinical events |
| [0005](adr/0005-deterministic-eligibility-ai-ranking.md) | Rules decide eligibility, AI ranks and explains, a nurse approves |
| [0006](adr/0006-agent-tools-via-mcp.md) | Agent tools via MCP, least privilege, no approve tool |
| [0007](adr/0007-length-of-stay-model.md) | Length-of-stay model in BigQuery ML, advisory only |
| [0008](adr/0008-slo-and-error-budget.md) | SLO on board freshness, with an error budget policy |
| [0009](adr/0009-phi-minimization.md) | Minimum necessary data on the bus and in the agent |

## 10. Quality requirements

Measured results are in [05-results.md](05-results.md) once the build and load test run.

## 11. Risks and technical debt

See [04-failure-modes.md](04-failure-modes.md). Known gaps in this version: no EHR write-back; Firestore adapter is specified but the local build uses SQLite with identical semantics; no staffing input to ranking.

## 12. Glossary

| Term | Meaning |
|---|---|
| ADT | Admit, discharge, transfer messages (HL7 v2 A01, A02, A03; A11/A13 cancel) |
| EVS | Environmental services (housekeeping); owns bed cleaning |
| Boarding | An admitted patient waiting in the ED for an inpatient bed |
| Board latency | Time from event publish to bed board update |
| Source sequence | Per-hospital monotonic number from the interface engine, used as a bed's version |
