"""Google Cloud Pub/Sub adapters (publisher + flow-controlled subscriber).

The local demo and load test use the in-process topic in `processor.py`. These classes run the same
`Processor.handle` against Pub/Sub. They need a GCP project or the Pub/Sub emulator
(set PUBSUB_EMULATOR_HOST); see deploy/README.md.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from opentelemetry import propagate

from .core import Event

TOPIC = "bed-events"
SUBSCRIPTION = "bed-board-processor"


def encode(ev: Event) -> tuple[bytes, dict[str, str]]:
    """Message body is the canonical JSON; attributes carry routing and W3C trace context."""
    attrs: dict[str, str] = {"hospital_id": ev.hospital_id, "event_type": ev.event_type,
                             "ce-specversion": "1.0", "ce-type": f"health.riverbend.bed.{ev.event_type.lower()}",
                             "ce-source": f"//edge/{ev.hospital_id}", "ce-id": ev.event_id}
    propagate.inject(attrs)
    return json.dumps(ev.to_wire(), separators=(",", ":")).encode(), attrs


def decode(data: bytes) -> Event:
    d = json.loads(data)
    ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    d["occurred_at"], d["published_at"] = ts(d["occurred_at"]), ts(d["published_at"])
    return Event(**d)


class PubSubPublisher:  # pragma: no cover - needs Pub/Sub
    def __init__(self, project: str):
        from google.cloud import pubsub_v1
        self.client = pubsub_v1.PublisherClient(
            publisher_options=pubsub_v1.types.PublisherOptions(enable_message_ordering=True))
        self.topic = self.client.topic_path(project, TOPIC)

    def publish(self, ev: Event):
        data, attrs = encode(ev)
        return self.client.publish(self.topic, data, ordering_key=ev.hospital_id, **attrs)


class PubSubSubscriber:  # pragma: no cover - needs Pub/Sub
    """Streaming pull with flow control (ADR 0004). Ack only after the store commit."""

    def __init__(self, project: str, processor, loop: asyncio.AbstractEventLoop, max_messages: int = 500):
        from google.cloud import pubsub_v1
        self.client = pubsub_v1.SubscriberClient()
        self.path = self.client.subscription_path(project, SUBSCRIPTION)
        self.flow = pubsub_v1.types.FlowControl(max_messages=max_messages, max_bytes=50 * 1024 * 1024)
        self.processor, self.loop = processor, loop

    def _callback(self, message):
        ctx = propagate.extract(dict(message.attributes))
        try:
            ev = decode(message.data)
        except Exception:
            message.nack()          # goes to the dead-letter topic after max delivery attempts
            return
        fut = asyncio.run_coroutine_threadsafe(self.processor.handle(ev), self.loop)
        outcome = fut.result()
        if outcome == "invalid":
            message.nack()
        else:
            message.ack()           # applied, duplicate and stale are all successful outcomes
        del ctx

    def start(self):
        return self.client.subscribe(self.path, callback=self._callback, flow_control=self.flow)
