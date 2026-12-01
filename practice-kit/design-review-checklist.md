# Design review checklist

Answer each item with a link to where the design addresses it, or "N/A because…". Items in **bold**
block build start for projects touching patient care or PHI.

## 1. Problem and outcomes
- [ ] **One-page brief: who it's for, what "good" looks like as measurable targets.**
- [ ] Baseline: how the work is done today, and its cost or delay.
- [ ] Out-of-scope list.

## 2. Architecture
- [ ] **Context and container diagrams (C4), current with the code.**
- [ ] Data flows marked where PHI is present.
- [ ] ADRs for every hard-to-reverse decision.
- [ ] Interfaces versioned (events, APIs, tools) with compatibility rules.

## 3. Correctness under real conditions
- [ ] **Delivery semantics stated (at-least-once? ordered?) and the design is safe under duplicates and reordering.**
- [ ] Idempotency key and conflict rule named.
- [ ] Partitioning: what is the hot key, and what happens when one partition is overloaded?
- [ ] Backpressure: what happens when input exceeds capacity? (Answer must not be "we drop data" for clinical events.)
- [ ] Reconciliation against the source of truth, and how drift is reported.

## 4. AI components
- [ ] **Deterministic/probabilistic seam drawn: what rules decide vs. what the model suggests.**
- [ ] **The model's tools are least-privilege; no tool performs an irreversible or clinical action without human approval.**
- [ ] Outputs validated server-side (schema, rules, citations); failure path when validation fails.
- [ ] Works when the model is down (fallback).
- [ ] Evaluation set with a pass bar, run in CI; red-team cases for prompt injection.
- [ ] ML models: baseline to beat, monitoring for drift **and calibration by segment**, retrain and promotion rule written in advance.

## 5. Reliability and operations
- [ ] **SLIs and SLOs in user terms, with an error budget policy.**
- [ ] Tracing across async boundaries (context propagated in messages).
- [ ] Failure-modes table: failure, detection, patient/staff impact, response.
- [ ] Load test with p50/p99 and the ceiling identified; scaling plan.
- [ ] Runbooks for the top three alerts.

## 6. Security and privacy
- [ ] **Minimum necessary data; PHI tokenized or removed before it leaves the source system.**
- [ ] Model endpoints covered by a BAA; prompts and outputs excluded from general logs.
- [ ] Access by role; approvals attributable to a person.
- [ ] Audit trail for every recommendation and decision.

## 7. Adoption
- [ ] The people who will use it reviewed the workflow (not just the screens).
- [ ] Trust signals visible in the product (freshness, reasons, citations).
- [ ] Rollout plan: pilot site, success measure, rollback.
