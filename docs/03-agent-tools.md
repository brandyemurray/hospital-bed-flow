# Placement agent: MCP tool specifications

The placement agent reaches data only through these five tools, served by `agent/mcp_server.py` over the Model Context Protocol. The tool set is the safety boundary (ADR 0006): there is no tool that assigns, approves, discharges or edits a bed.

All tools are scoped to **one hospital** and, where relevant, **one encounter** per call. Patients appear only as pseudonymized tokens (ADR 0009).

## get_bed_board
Current state of beds in one hospital, optionally filtered.

| Input | Type | Notes |
|---|---|---|
| `hospital_id` | string, required | e.g. `H017` |
| `unit_type` | `ICU` \| `STEPDOWN` \| `MED_SURG`, optional | |
| `status` | `READY` \| `OCCUPIED` \| `DIRTY` \| `CLEANING` \| `BLOCKED`, optional | |

Returns up to 200 beds: `bed_id`, `unit_id`, `unit_type`, `status`, `version`, `room_type` (`PRIVATE`/`SEMI`), `negative_pressure`, `telemetry`, `roommate_sex` (if semi-private and occupied), `held_until`, `unit_specialty`, `unit_occupancy_pct`, and `board_lag_seconds` (how fresh the hospital's board is).

## get_patient_needs
Placement attributes for one encounter awaiting a bed.

| Input | Type |
|---|---|
| `encounter_id` | string, required |

Returns `hospital_id`, `acuity`, `isolation`, `telemetry`, `sex_for_room`, `service_line`, `age_band`, `waiting_since`. No identifiers, no notes.

## check_eligibility
Runs the deterministic rules for one encounter against one or more beds.

| Input | Type |
|---|---|
| `encounter_id` | string, required |
| `bed_ids` | list of strings, required (max 50) |

Returns, per bed, `eligible` (bool), `passed` (rule IDs) and `failed` (rule IDs with a plain-English reason). Rules version is included (e.g. `rules-2026.12.1`).

| Rule | Plain English |
|---|---|
| R01 | The bed is ready: clean, unblocked, unoccupied |
| R02 | The unit's level of care matches the patient's acuity |
| R03 | Airborne isolation requires a negative-pressure room |
| R04 | Contact or droplet isolation requires a private room |
| R05 | Patients needing telemetry get a telemetry-capable bed |
| R06 | In a semi-private room, the roommate's sex for room assignment matches |
| R07 | The bed is not held for a scheduled admission in the next 4 hours |
| R08 | The bed is in the patient's hospital |

## predict_length_of_stay
Latest length-of-stay prediction for an encounter.

| Input | Type |
|---|---|
| `encounter_id` | string, required |

Returns `prediction_id`, `model_version`, `predicted_days`, `p10_days`, `p90_days` and `scored_at`. Advisory only (ADR 0007).

## propose_placement
Stores a ranked recommendation for human review.

| Input | Type |
|---|---|
| `encounter_id` | string, required |
| `candidates` | list of 1–3 `{rank, bed_id, reason, citations[]}` |

Server-side checks before anything is stored:
1. The proposal matches `schemas/placement-proposal.schema.json`.
2. Every candidate bed passes all rules **at the current bed version** (re-checked, not trusted from the agent).
3. Every candidate cites at least one rule, its bed version, and the length-of-stay prediction if the reason mentions stay length.
4. Reasons are at most 400 characters and contain no patient identifiers.

Returns `proposal_id` and `status: PENDING_APPROVAL`, or a list of validation errors the agent must fix. The proposal appears in the charge nurse's queue; only a human can approve or reject it.

## What the agent is told
- Recommend up to three beds, best first, only from beds that `check_eligibility` marked eligible.
- Explain each choice in one or two sentences a charge nurse would accept, citing data.
- Prefer: a unit whose specialty matches the service line; lower unit occupancy; for predicted stays over 4 days, beds not near the ED step-down overflow; for short stays, beds on units with discharges expected today.
- If no bed is eligible, say so and list the closest misses with the failing rules; do not propose.
