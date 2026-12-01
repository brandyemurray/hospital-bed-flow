# ADR 0002: Idempotent, order-safe processing with per-bed versions

**Status:** Accepted · **Date:** 2026-12-01

## Context
Pub/Sub delivers at least once. Interface engines retry and replay. Events for one hospital can arrive out of order (a discharge before the transfer that preceded it). A board that applies events in arrival order will show discharged patients in beds and occupied beds as empty.

## Decision
1. **Deduplicate on `event_id`.** The processor records every applied `event_id` (retained 7 days). A repeat is acknowledged and counted, never reapplied.
2. **Version every bed with `source_seq`.** A bed's state carries the sequence of the last event applied to it. An event changes a bed only if its `source_seq` is greater than the bed's current version (a conditional write: compare-and-set in Firestore, `UPDATE ... WHERE version < :seq` in SQL).
3. **Late events are kept, not applied.** An older event that arrives after a newer one is written to the bed's history for audit and analytics, and counted as `stale_ignored`, but does not move the bed backwards.
4. **Transfers touch two beds.** The source bed is vacated and the destination occupied, each under its own version check, in one transaction.
5. **Cancellations are events, not deletes.** CANCEL_ADMIT and CANCEL_DISCHARGE carry newer sequences and restore the prior state explicitly.

## Consequences
- Replaying any mix of duplicates and shuffled events produces the same board as the clean sequence. This is the central test in `tests/test_idempotency.py`.
- Correctness does not depend on Pub/Sub ordering, so ordering keys become a latency optimization, not a correctness requirement.
- A nightly reconciliation compares the board to the EHR census and reports drift.
