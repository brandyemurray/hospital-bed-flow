# ADR 0009: Minimum necessary data on the bus and in the agent

**Status:** Accepted · **Date:** 2026-12-01

## Context
Bed management needs to know a patient's placement needs, not who they are. Every system that holds identifiers widens the breach surface and the audit scope, and anything sent to a language model must be treated as disclosed to that service.

## Decision
- The edge adapter replaces MRN and encounter numbers with keyed-hash tokens (key held in Secret Manager, rotated yearly) and drops names, dates of birth, addresses and free text.
- Events and agent context carry only placement attributes: acuity, isolation, telemetry, sex for room assignment, service line, age band.
- The bed board UI re-identifies patients only for users authorized in the EHR, by calling back to the EHR with the token.
- Model calls go through an approved endpoint covered by a BAA, with logging that excludes payloads.

## Consequences
- A leaked event stream or agent transcript exposes no direct identifiers.
- Analytics on tokens still supports length-of-stay modeling and flow metrics.
