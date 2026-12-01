# Product brief: Bed Flow

**Network:** Riverbend Health, a fictional network of 180 hospitals and about 38,000 staffed beds.
**Status:** Design approved for build. Everything in this repository uses synthetic data.

## The problem

When an emergency department decides to admit a patient, someone has to find a bed. Today that someone is a house supervisor or bed manager working from a bed board that is often wrong:

- **The board lags the truth.** Admissions, transfers and discharges (ADT) arrive from each hospital's interface engine in bursts. After an interface hiccup, a hospital can replay two hours of messages at once, and the board falls minutes behind exactly when the ED is busiest.
- **Duplicates and out-of-order messages corrupt it.** Interface engines retry. A discharge can arrive before the transfer that preceded it. A naive board shows a discharged patient still in a bed, or an empty bed that is occupied.
- **Placement is manual and inconsistent.** Matching a patient to a bed means checking isolation needs, telemetry, unit specialty, sex for semi-private rooms and expected length of stay across several screens. Two supervisors make two different decisions for the same patient.

Every stale or wrong bed costs ED boarding time. Patients wait in hallways for beds that exist.

## Who it's for

| User | What they need |
|---|---|
| House supervisor / bed manager | A board they can trust, and a ranked, explained shortlist of beds for each admission |
| Charge nurse | To approve or reject a placement for their unit, with the reasons in front of them |
| Environmental services (EVS) lead | To see which beds are dirty, being cleaned or ready |
| Patient flow director (network) | Boarding hours, board freshness and placement turnaround across all 180 hospitals |
| Architecture practice | A reference design other AI projects can copy: event-driven, idempotent, observable, human-approved |

## What "good" looks like

| Outcome | Measure | Target |
|---|---|---|
| The board is current | Admit/transfer/discharge event → bed board updated | 99% within 5 seconds (SLO) |
| The board is correct | Bed state after replaying duplicates and out-of-order events equals state from the clean sequence | 100% in tests; 0 regressions in production reconciliation |
| Bursts don't break it | Replay of a 2-hour backlog from many hospitals | No events lost; board catches up; latency recovers within the error budget |
| Placement is faster and consistent | Time from bed request to approved placement | Median under 10 minutes (baseline assumed ~35) |
| Humans stay in charge | Placements made without a nurse's approval | 0 (enforced by design, not policy) |
| Recommendations are explainable | Recommendations that cite the rules, beds and predictions they used | 100% |

## Scope

**In scope**
- Canonical ADT event schema and an event pipeline that is idempotent and order-safe, partitioned by hospital.
- A bed board service (current state per bed) and a bed board UI.
- A placement agent that ranks eligible beds and explains why, with deterministic eligibility rules and a required human approval.
- A length-of-stay model (BigQuery ML) used as one input to placement.
- Observability: OpenTelemetry tracing and metrics, SLOs and an error budget.
- A Google Cloud deployment (Pub/Sub, Cloud Run, Firestore, BigQuery).

**Out of scope (for this version)**
- Writing back to the EHR. Approved placements are published as events for the EHR bed-request workflow to consume.
- Staffing and nurse-to-patient ratios (a natural next input).
- Transfer center (between-hospital) placement.

## Principles

1. **Deterministic where it must be right, AI where it helps.** Whether a bed is *allowed* is a rule. Which allowed bed is *best*, and why, is where AI helps.
2. **A human approves every placement.** The agent has no tool that can assign a bed.
3. **Never drop a clinical event.** Under load, slow down and catch up; shed analytics before clinical work.
4. **Minimum necessary data.** Patients are pseudonymized tokens. No names, MRNs or notes reach the event bus or the agent.
5. **Every number on the board can be traced back to an event.**

## Risks and open questions

- Interface engines differ by hospital. The canonical schema absorbs this at the edge; mapping quality needs a per-hospital certification step.
- Length-of-stay predictions can be wrong for whole groups of patients (the lesson from the clinic no-show project). Monitor calibration by service line, not just overall.
- Adoption: if supervisors don't trust the board, they keep a whiteboard. Freshness must be visible on screen.
