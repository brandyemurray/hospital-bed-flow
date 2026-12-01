# ADR 0006: Agent tools via MCP, least privilege, no approve tool

**Status:** Accepted · **Date:** 2026-12-01

## Context
The agent needs data (bed board, patient needs, length-of-stay predictions) and one action (propose). Giving it database access or a general API would let a prompt-injected or confused agent read more than it needs or change state.

## Decision
Expose a small, typed tool set through a Model Context Protocol (MCP) server (`docs/03-agent-tools.md`):
`get_bed_board`, `get_patient_needs`, `check_eligibility`, `predict_length_of_stay`, `propose_placement`.
- Read tools return only the fields placement needs, scoped to one hospital and one encounter per call.
- `propose_placement` validates against the proposal schema and the eligibility rules server-side, then stores a `PENDING_APPROVAL` proposal.
- There is **no** tool to approve, assign, discharge or edit a bed. Approval exists only in the human UI, behind role-based access.
- Every tool call is logged with the encounter, the arguments and the result size.

## Consequences
- The same tools serve any MCP-capable model or agent framework, so the model can change without changing the safety boundary.
- New agent capabilities require a new reviewed tool, which is the right amount of friction.
