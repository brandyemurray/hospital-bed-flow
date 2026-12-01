"""Board processor: partitioned, flow-controlled, idempotent apply (ADRs 0002-0004).

Locally the "topic" is a set of unbounded subscription queues (standing in for Pub/Sub's durable
storage) and each worker holds at most `max_outstanding` messages in memory (standing in for Pub/Sub
flow control). When workers fall behind, the backlog grows in the topic, not in the workers.
`bus.PubSubSubscriber` runs the same `Worker.handle` against real Pub/Sub.
"""
from __future__ import annotations

import asyncio
import time
import zlib
from dataclasses import dataclass, field

from . import telemetry
from .core import Event, InvalidEvent, MemoryStore, ADT_TYPES


def partition_for(hospital_id: str, n: int) -> int:
    """Stable hash so a hospital always lands on the same worker (ADR 0003)."""
    return zlib.crc32(hospital_id.encode()) % n


@dataclass
class Stats:
    latencies: list[float] = field(default_factory=list)      # ADT only, seconds (the SLI)
    outcomes: dict = field(default_factory=lambda: {"applied": 0, "duplicate": 0, "stale": 0,
                                                    "invalid": 0, "unknown_bed": 0})
    max_inflight: int = 0
    backlog_samples: list[tuple[float, int, int]] = field(default_factory=list)   # (t, topic backlog, inflight)
    applied_timeline: list[tuple[float, float]] = field(default_factory=list)     # (t, latency) sampled


class Processor:
    def __init__(self, store: MemoryStore, n_workers: int = 16, max_outstanding: int = 500,
                 write_latency_s: float = 0.004, clock=time.monotonic):
        self.store = store
        self.n = n_workers
        self.max_outstanding = max_outstanding
        self.write_latency_s = write_latency_s
        self.clock = clock
        self.topic = [asyncio.Queue() for _ in range(n_workers)]       # durable backlog (Pub/Sub)
        self.inflight = [0] * n_workers
        self.stats = Stats()
        self.tel = telemetry.setup()
        self._tasks: list[asyncio.Task] = []

    # publisher side -----------------------------------------------------------------------------
    def publish(self, ev: Event) -> None:
        ev.published_at = self.clock()
        self.topic[partition_for(ev.hospital_id, self.n)].put_nowait(ev)

    def backlog(self) -> int:
        return sum(q.qsize() for q in self.topic)

    # subscriber side ----------------------------------------------------------------------------
    async def _worker(self, i: int) -> None:
        q = self.topic[i]
        while True:
            # Flow control: pull at most max_outstanding messages; the rest stay in the topic.
            batch = [await q.get()]
            while len(batch) < self.max_outstanding and not q.empty():
                batch.append(q.get_nowait())
            self.inflight[i] = len(batch)
            self.stats.max_inflight = max(self.stats.max_inflight, len(batch))
            for ev in batch:
                await self.handle(ev)
                self.inflight[i] -= 1
                q.task_done()

    async def handle(self, ev: Event) -> str:
        tracer = self.tel["tracer"]
        with tracer.start_as_current_span("apply_event", attributes={
                "bed.hospital_id": ev.hospital_id, "bed.event_type": ev.event_type}) as span:
            try:
                ev.validate()
            except InvalidEvent:
                self.stats.outcomes["invalid"] += 1
                self.tel["events"].add(1, {"outcome": "invalid"})
                return "invalid"                       # in GCP: nack -> dead-letter topic after 5 attempts
            if self.write_latency_s:
                await asyncio.sleep(self.write_latency_s)   # stands in for the Firestore transaction round trip
            now = self.clock()
            outcome = self.store.apply(ev, now)
            span.set_attribute("bed.outcome", outcome)
        self.stats.outcomes[outcome] = self.stats.outcomes.get(outcome, 0) + 1
        self.tel["events"].add(1, {"outcome": outcome})
        if outcome == "applied" and ev.event_type in ADT_TYPES:
            lat = now - ev.published_at
            self.stats.latencies.append(lat)
            self.tel["latency"].record(lat, {"hospital_id": ev.hospital_id})
        return outcome

    async def _sampler(self, every: float = 0.25) -> None:
        t0 = self.clock()
        while True:
            self.stats.backlog_samples.append((self.clock() - t0, self.backlog(), sum(self.inflight)))
            await asyncio.sleep(every)

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._worker(i)) for i in range(self.n)]
        self._tasks.append(asyncio.create_task(self._sampler()))

    async def drain(self) -> None:
        await asyncio.gather(*(q.join() for q in self.topic))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
