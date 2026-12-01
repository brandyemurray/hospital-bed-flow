# ADR 0005: Rules decide eligibility, AI ranks and explains, a nurse approves

**Status:** Accepted · **Date:** 2026-12-01

## Context
Some placement constraints are not negotiable: an airborne-isolation patient needs a negative-pressure room; an ICU patient needs an ICU bed; semi-private rooms must respect the patient's sex for room assignment. Others are judgment: which of three acceptable beds is best given expected length of stay, nursing workload and upcoming discharges. A language model is good at weighing and explaining the second kind and unacceptable for the first.

## Decision
The placement flow has three seams:
1. **Deterministic eligibility.** Versioned rules (`R01`–`R08`) filter beds. Rules are code, unit-tested, and explainable by ID. No bed that fails a rule can be recommended.
2. **AI ranking and explanation.** The agent ranks only eligible beds and writes a short reason for each, citing the rules, bed versions and predictions it used (`schemas/placement-proposal.schema.json`). A validator rejects proposals with uncited claims or ineligible beds. If the model is unavailable, a deterministic scorer produces the ranking, so the workflow never depends on the model being up.
3. **Human approval.** A proposal is `PENDING_APPROVAL` until a charge nurse or bed manager approves or rejects it in the UI. Only then is a placement event published.

## Consequences
- Wrong-but-confident AI output can only reorder acceptable beds, never produce an unsafe one.
- Every recommendation is auditable: rules version, model version, bed versions and the approver.
- Rejections with reasons become evaluation data for improving the ranking.
