# ADR 0004: Backpressure, never drop clinical events

**Status:** Accepted · **Date:** 2026-12-01

## Context
After an interface outage, hospitals replay backlogs. If the processor accepts work faster than it can apply it, memory grows until it crashes, and a crash during a surge is the worst time to lose the board.

## Decision
- Every partition has a **bounded queue**. When it is full, the consumer stops pulling (Pub/Sub flow control: max outstanding messages and bytes). Messages wait safely in Pub/Sub, which is durable, instead of in memory.
- Clinical events are **never dropped**. Analytics fan-out (the BigQuery subscription) is a separate subscription and can lag without affecting the board.
- Queue depth and consumer lag are first-class metrics with an alert, so "behind but catching up" is visible on the board ("Updated 2 min ago") rather than silent.

## Consequences
- Under overload, latency rises but correctness and memory stay bounded. The load test demonstrates this: p99 rises during a replay, then recovers.
- The SLO (ADR 0008) absorbs short replays in the error budget; sustained lag triggers scaling (more workers, up to one per partition).
