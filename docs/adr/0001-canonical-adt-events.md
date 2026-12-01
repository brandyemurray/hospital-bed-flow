# ADR 0001: Normalize ADT to one canonical event at the edge

**Status:** Accepted · **Date:** 2026-12-01

## Context
180 hospitals send HL7 v2 ADT through different interface engines with different segment usage, codes and retry behavior. Environmental services (EVS) bed-cleaning status comes from a separate system. Every consumer that parses raw HL7 re-implements the same mapping and gets it slightly differently.

## Decision
An edge adapter per hospital translates ADT (A01, A02, A03, A11, A13) and EVS updates into one canonical JSON event (`schemas/adt-event.schema.json`), wrapped in a CloudEvents envelope and published to one Pub/Sub topic. The adapter assigns a stable `event_id` from the HL7 message control ID and assigns `source_seq`, one monotonic sequence per hospital across both the ADT and EVS feeds, in the order the edge receives them (ADT carries the interface engine's own order; EVS updates are interleaved by arrival). One sequence per hospital is what makes bed versions comparable (ADR 0002). Events carry pseudonymized tokens, not identifiers (ADR 0009).

## Consequences
- Consumers (bed board, analytics, the agent) never parse HL7.
- Mapping quality becomes a per-hospital onboarding gate: each adapter must pass a certification suite of recorded messages before going live.
- Schema changes are versioned (`schema_version`); consumers accept N and N-1.
