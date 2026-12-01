"""Cloud Run entry point for the board processor: Pub/Sub streaming pull -> Firestore.

    GOOGLE_CLOUD_PROJECT=my-project python -m bedflow.worker

Status: wiring for Google Cloud; not yet run against live Pub/Sub/Firestore (see README, "What's
tested where").
"""
from __future__ import annotations

import asyncio
import os

from .bus import PubSubSubscriber
from .processor import Processor
from .store_firestore import FirestoreStore


async def main() -> None:  # pragma: no cover
    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    proc = Processor(FirestoreStore(), n_workers=1, write_latency_s=0)   # Firestore round trip is real here
    loop = asyncio.get_running_loop()
    future = PubSubSubscriber(project, proc, loop, max_messages=int(os.getenv("MAX_OUTSTANDING", "500"))).start()
    await loop.run_in_executor(None, future.result)


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
