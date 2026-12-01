"""Load test: capacity ramp and an EHR-downtime replay, with correctness checked at the end.

Network-wide, bed events average well under 1 per second. These tests push far past that to find
the ceiling and to show what backpressure does when the processor can't keep up.

    python -m loadtest.run            # writes loadtest/results.json and docs/images/*.png
"""
from __future__ import annotations

import asyncio
import json
import resource
import statistics
import time
from pathlib import Path

from bedflow.core import MemoryStore
from bedflow.network import build_network
from bedflow.processor import Processor
from bedflow.simulator import chaos, clean_stream, truth

ROOT = Path(__file__).parents[1]
WORKERS, MAX_OUT, WRITE_MS = 16, 500, 4


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def build_streams(hours: float):
    net = build_network()
    census, clean, chaotic = {}, {}, []
    for i, (hid, h) in enumerate(net.items()):
        c, ev = clean_stream(h, hours=hours, seed=1000 + i)
        census.update(c)
        clean[hid] = ev
        ch = chaos(ev, seed=5000 + i)
        n = max(1, len(ch))
        chaotic += [(k / n, j, e) for j, (k, e) in enumerate(zip(range(n), ch))]
    chaotic.sort(key=lambda x: (x[0], x[1]))
    expected = {}
    for hid, ev in clean.items():
        hc = {b: s for b, s in census.items() if b.startswith(hid)}
        expected.update(truth(ev, hc))
    return census, [e for _, _, e in chaotic], expected


async def offered_load(proc: Processor, events, rate: float, seconds: float, start: int = 0) -> int:
    """Publish at `rate` events/s for `seconds`, in 10 ms ticks. Returns how many were published."""
    tick, i = 0.01, start
    per_tick = rate * tick
    owed = 0.0
    t_end = time.monotonic() + seconds
    while time.monotonic() < t_end and i < len(events):
        owed += per_tick
        while owed >= 1 and i < len(events):
            proc.publish(events[i]); i += 1; owed -= 1
        await asyncio.sleep(tick)
    return i - start


async def ramp(events, census):
    steps = []
    for rate in (500, 1000, 2000, 3000, 4000, 5000, 6000):
        store = MemoryStore(census); store.seed(census)
        proc = Processor(store, n_workers=WORKERS, max_outstanding=MAX_OUT, write_latency_s=WRITE_MS / 1000)
        proc.start()
        t0 = time.monotonic()
        sent = await offered_load(proc, events, rate, seconds=12)
        publish_s = time.monotonic() - t0
        backlog_at_end = proc.backlog()
        applied_during = sum(proc.stats.outcomes.values())
        await proc.drain()
        await proc.stop()
        lat = proc.stats.latencies
        steps.append({
            "offered_per_s": rate, "published": sent,
            "processed_per_s_during": round(applied_during / publish_s),
            "backlog_when_publishing_stopped": backlog_at_end,
            "p50_s": pct(lat, 50), "p95_s": pct(lat, 95), "p99_s": pct(lat, 99),
            "within_5s_pct": round(100 * sum(x <= 5 for x in lat) / len(lat), 2) if lat else None,
            "max_inflight_messages": proc.stats.max_inflight,
        })
        print(f"ramp {rate:>5}/s: processed {steps[-1]['processed_per_s_during']}/s, "
              f"p99 {steps[-1]['p99_s']:.3f}s, backlog {backlog_at_end}")
    return steps


async def downtime_replay(events, census, expected, steady_rate=1000, backlog_events=60_000):
    """Steady traffic, then many hospitals release a backlog at once (EHR downtime recovery)."""
    store = MemoryStore(census); store.seed(census)
    proc = Processor(store, n_workers=WORKERS, max_outstanding=MAX_OUT, write_latency_s=WRITE_MS / 1000)
    proc.start()
    timeline = []
    t0 = time.monotonic()

    async def watch():
        last = 0
        while True:
            lat = proc.stats.latencies
            window = lat[last:]; last = len(lat)
            timeline.append({"t": round(time.monotonic() - t0, 2), "backlog": proc.backlog(),
                             "inflight": sum(proc.inflight),
                             "p99_s": pct(window, 99), "applied": len(lat)})
            await asyncio.sleep(0.5)
    w = asyncio.create_task(watch())
    i = 0
    i += await offered_load(proc, events, steady_rate, seconds=8, start=i)
    burst_at = time.monotonic() - t0
    for ev in events[i:i + backlog_events]:          # the replay: published all at once
        proc.publish(ev)
    i += backlog_events
    i += await offered_load(proc, events, steady_rate, seconds=25, start=i)
    await proc.drain()
    end = time.monotonic() - t0
    await asyncio.sleep(0.6)
    w.cancel()
    lat = list(proc.stats.latencies)          # the measured scenario ends here
    for ev in events[i:]:                     # then deliver the rest so the whole board can be checked
        proc.publish(ev)
    await proc.drain(); await proc.stop()
    snap = store.snapshot()
    wrong = sum(snap[b] != expected[b] for b in expected)
    recovered = next((p["t"] for p in timeline if p["t"] > burst_at and p["backlog"] == 0), None)
    res = {
        "steady_rate_per_s": steady_rate, "backlog_released": backlog_events, "burst_at_s": round(burst_at, 2),
        "backlog_drained_at_s": recovered, "total_events": len(events), "run_s": round(end, 1),
        "peak_backlog": max(p["backlog"] for p in timeline), "max_inflight_messages": proc.stats.max_inflight,
        "inflight_bound": WORKERS * MAX_OUT,
        "p50_s": pct(lat, 50), "p99_s": pct(lat, 99), "within_5s_pct": round(100 * sum(x <= 5 for x in lat) / len(lat), 2),
        "adt_events_measured": len(lat), "adt_events_over_5s": sum(x > 5 for x in lat),
        "outcomes": proc.stats.outcomes, "beds_wrong_vs_truth": wrong, "beds_checked": len(expected),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
        "timeline": timeline,
    }
    print(f"replay: peak backlog {res['peak_backlog']}, drained at {recovered}s (burst at {res['burst_at_s']}s), "
          f"p99 {res['p99_s']:.2f}s, {res['within_5s_pct']}% within 5 s, beds wrong {wrong}/{len(expected)}")
    return res


async def scale_out(events, census, rate, workers):
    store = MemoryStore(census); store.seed(census)
    proc = Processor(store, n_workers=workers, max_outstanding=MAX_OUT, write_latency_s=WRITE_MS / 1000)
    proc.start()
    t0 = time.monotonic()
    await offered_load(proc, events, rate, seconds=12)
    publish_s = time.monotonic() - t0
    done, backlog = sum(proc.stats.outcomes.values()), proc.backlog()
    await proc.drain(); await proc.stop()
    lat = proc.stats.latencies
    r = {"workers": workers, "offered_per_s": rate, "processed_per_s_during": round(done / publish_s),
         "backlog_when_publishing_stopped": backlog, "p99_s": pct(lat, 99)}
    print("scale-out:", r)
    return r


def charts(res):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, MUTED, TEAL, CORAL, RULE = "#15292E", "#55686C", "#2B6270", "#DE5C63", "#C9DAD6"
    out = ROOT / "docs/images"; out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 12, "axes.edgecolor": RULE, "axes.labelcolor": MUTED,
                         "xtick.color": MUTED, "ytick.color": MUTED})

    # ramp
    r = res["ramp"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 5.2))
    x = [s["offered_per_s"] for s in r]
    a.plot(x, x, ls=":", color=RULE, label="Offered")
    a.plot(x, [s["processed_per_s_during"] for s in r], marker="o", color=TEAL, lw=2.5, label="Processed")
    a.set_title("Throughput: where the ceiling is", loc="left", color=INK, fontweight="bold")
    a.set_xlabel("Offered load (events/s)"); a.set_ylabel("Events/s"); a.legend(frameon=False)
    b.plot(x, [s["p99_s"] for s in r], marker="o", color=CORAL, lw=2.5, label="p99")
    b.plot(x, [s["p50_s"] for s in r], marker="o", color=TEAL, lw=2, ls="--", label="p50")
    b.axhline(5, color=INK, lw=1, ls=":"); b.text(x[0], 5.3, "SLO: 5 s", color=INK, fontsize=10)
    b.set_yscale("log"); b.set_title("Board latency vs load", loc="left", color=INK, fontweight="bold")
    b.set_xlabel("Offered load (events/s)"); b.set_ylabel("Seconds (log)"); b.legend(frameon=False)
    for ax in (a, b):
        ax.grid(color=RULE, lw=0.6); [ax.spines[s].set_visible(False) for s in ("top", "right")]
    fig.text(0.01, 0.01, f"{WORKERS} workers · {WRITE_MS} ms simulated store write · synthetic data",
             color=MUTED, fontsize=9)
    fig.tight_layout(rect=(0, 0.03, 1, 1)); fig.savefig(out / "loadtest-ramp.png", dpi=110, facecolor="white")

    # replay
    d = res["replay"]; tl = d["timeline"]
    fig, a = plt.subplots(figsize=(13, 5.2))
    t = [p["t"] for p in tl]
    a.fill_between(t, [p["backlog"] for p in tl], color=TEAL, alpha=0.25, label="Waiting in the topic (backlog)")
    a.plot(t, [p["inflight"] for p in tl], color=TEAL, lw=2, label="Held in worker memory (capped)")
    a.axhline(d["inflight_bound"], color=TEAL, lw=1, ls=":")
    a.set_ylabel("Messages"); a.set_xlabel("Seconds")
    b = a.twinx()
    b.plot(t, [p["p99_s"] if p["p99_s"] is not None else float("nan") for p in tl], color=CORAL, lw=2.5,
           label="p99 board latency (0.5 s windows)")
    b.axhline(5, color=CORAL, lw=1, ls=":"); b.set_ylabel("Seconds", color=CORAL)
    a.axvline(d["burst_at_s"], color=INK, lw=1); a.text(d["burst_at_s"] + 0.3, a.get_ylim()[1] * 0.92,
                                                         f"{d['backlog_released']:,} backlogged events released",
                                                         color=INK, fontsize=10)
    a.set_title("EHR downtime recovery: latency rises, memory doesn't, the backlog drains", loc="left",
                color=INK, fontweight="bold")
    h1, l1 = a.get_legend_handles_labels(); h2, l2 = b.get_legend_handles_labels()
    a.legend(h1 + h2, l1 + l2, frameon=False, loc="center right")
    for ax in (a, b):
        [ax.spines[s].set_visible(False) for s in ("top",)]
    a.grid(color=RULE, lw=0.6)
    fig.text(0.01, 0.01, f"Steady {d['steady_rate_per_s']:,}/s plus replay · {d['beds_wrong_vs_truth']} of "
             f"{d['beds_checked']:,} beds wrong after duplicates and reordering", color=MUTED, fontsize=9)
    fig.tight_layout(rect=(0, 0.03, 1, 1)); fig.savefig(out / "loadtest-replay.png", dpi=110, facecolor="white")


async def main():
    t = time.time()
    census, events, expected = build_streams(hours=72)
    print(f"{len(events):,} events for {len(census):,} beds built in {time.time() - t:.1f}s")
    res = {"config": {"workers": WORKERS, "max_outstanding_per_worker": MAX_OUT, "write_ms": WRITE_MS,
                      "events": len(events), "beds": len(census)}}
    res["ramp"] = await ramp(events, census)
    res["replay"] = await downtime_replay(events, census, expected)
    # Realistic case: a 4-hour network-wide EHR downtime releases ~4 hours of events at once.
    per_hour = len(events) / 72
    res["realistic_replay"] = await downtime_replay(events, census, expected, steady_rate=5,
                                                    backlog_events=int(per_hour * 4))
    res["realistic_replay"].pop("timeline")
    # Scale-out: same 6,000/s offered load with twice the workers.
    res["scale_out_32_workers"] = await scale_out(events, census, 6000, 32)
    adt = sum(e.event_type in ("ADMIT", "TRANSFER", "DISCHARGE", "CANCEL_ADMIT", "CANCEL_DISCHARGE") for e in events)
    res["volume"] = {"events_per_day_network": round(len(events) / 3), "adt_per_28_days": round(adt / 3 * 28),
                     "avg_events_per_s": round(len(events) / (72 * 3600), 2)}
    (ROOT / "loadtest/results.json").write_text(json.dumps(res, indent=1))
    charts(res)


if __name__ == "__main__":
    asyncio.run(main())
