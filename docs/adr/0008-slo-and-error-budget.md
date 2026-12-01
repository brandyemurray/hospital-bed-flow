# ADR 0008: SLO on board freshness, with an error budget policy

**Status:** Accepted · **Date:** 2026-12-01

## Context
"Real time" means nothing without a number. The user-visible promise is that the board reflects what happened.

## Decision
- **SLI (latency):** for ADMIT, TRANSFER and DISCHARGE events, `board_updated_at - published_at`.
- **SLO:** 99% of those events update the board within **5 seconds**, measured over a rolling 28 days.
- **SLI (correctness):** nightly reconciliation mismatches between board and EHR census. **SLO:** below 0.1% of occupied beds.
- **Error budget:** 1% of events may exceed 5 s. At ~550,000 ADT events per 28 days, that is about 5,500 slow events.
- **Policy:** burn alerts at 2% of budget in 1 hour (page) and 10% in 6 hours (ticket). If the budget is exhausted, feature work on the pipeline pauses for reliability work until it recovers.

## Consequences
- Replays after outages spend budget visibly instead of being "normal."
- The board shows its own freshness, so humans know when to double-check.
