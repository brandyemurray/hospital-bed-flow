# SLOs and error budget

From ADR 0008. Defined in Cloud Monitoring (`ops/slo-board-latency.json`) and computed from the
`board_latency_seconds` OpenTelemetry histogram, whose buckets include a 5-second boundary so the SLI
is exact.

| SLI | Definition | SLO | Window |
|---|---|---|---|
| Board latency | ADMIT/TRANSFER/DISCHARGE events where `board_updated_at - published_at <= 5 s`, over all such events | **99%** | 28 days, rolling |
| Board correctness | Occupied beds matching the nightly EHR census | **99.9%** | Nightly |
| Placement turnaround | Bed request to approved placement (median) | < 10 min | Weekly review (not paged) |

## Error budget

About 547,000 ADT events per 28 days network-wide (measured from the simulator's volume), so 1% is
about **5,500 events** allowed to take longer than 5 seconds.

| Burn alert | Condition | Action |
|---|---|---|
| Fast burn | 2% of the 28-day budget in 1 hour (14.4x burn rate) | Page on-call |
| Slow burn | 10% of the budget in 6 hours (6x) | Ticket, next business day |
| Exhausted | Budget at 0 | Freeze pipeline feature work; reliability work until recovered |

## What spends budget (from the load test, `docs/05-results.md`)

- A realistic 4-hour, network-wide EHR downtime replay (about 7,100 events) drained in about 2.5 s with
  p99 2.7 s: **no budget spent**.
- A replay of 60,000 events on top of 1,000 events/s (far beyond normal) put 23,165 of 34,266 ADT
  events over 5 s: **about 4.2x the monthly budget** in under a minute. Response: scale workers (32 workers
  raised the ceiling from ~3,200/s to ~5,350/s) and replay large backlogs per hospital in sequence.

## Dashboards

1. Board latency p50/p99 by hospital and SLO compliance.
2. Consumer lag and topic backlog per partition; worker in-flight vs. bound.
3. Outcomes: applied, duplicate, stale, invalid (dead-lettered).
4. Per-hospital freshness (last event age) with the 30-minute daytime heartbeat alert (failure mode F4).
5. Placement: proposals created, rejected by validator, approved, rejected by nurses, expired.
