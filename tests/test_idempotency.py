"""The central correctness property (ADR 0002): duplicates and reordering never change the final board."""
import json
import random
from pathlib import Path

import jsonschema
import pytest

from bedflow.bus import decode, encode
from bedflow.core import Event, InvalidEvent, MemoryStore, NaiveStore
from bedflow.network import build_network
from bedflow.simulator import chaos, clean_stream, truth

NET = build_network()
SCHEMA = json.loads((Path(__file__).parents[1] / "schemas/adt-event.schema.json").read_text())


def run(store_cls, census, events):
    s = store_cls(census)
    s.seed(census)
    for ev in events:
        s.apply(ev, ev.published_at)
    return s.snapshot()


@pytest.mark.parametrize("hid", [f"H{i:03d}" for i in range(1, 181, 9)])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_chaotic_stream_matches_truth(hid, seed):
    census, events = clean_stream(NET[hid], hours=48, seed=seed)
    expected = truth(events, census)
    assert run(MemoryStore, census, chaos(events, seed=seed + 100)) == expected


def test_reversed_and_doubled_stream_matches_truth():
    census, events = clean_stream(NET["H042"], hours=72, seed=5)
    expected = truth(events, census)
    assert run(MemoryStore, census, list(reversed(events))) == expected
    assert run(MemoryStore, census, events + events) == expected
    shuffled = events[:]
    random.Random(9).shuffle(shuffled)
    assert run(MemoryStore, census, shuffled) == expected


def test_naive_board_goes_wrong():
    """Without dedupe and versions, the same chaos corrupts the board. This is the problem we're solving."""
    wrong = 0
    for i, hid in enumerate(["H003", "H050", "H101", "H150"]):
        census, events = clean_stream(NET[hid], hours=48, seed=i)
        expected = truth(events, census)
        got = run(NaiveStore, census, chaos(events, seed=i + 100))
        wrong += sum(got[b] != expected[b] for b in expected)
    assert wrong > 0


def test_duplicates_and_stale_are_counted_not_applied():
    census, events = clean_stream(NET["H010"], hours=24, seed=1)
    s = MemoryStore(census); s.seed(census)
    for ev in events:
        s.apply(ev, 0)
    before = s.snapshot()
    assert all(s.apply(ev, 0) == "duplicate" for ev in events)
    assert s.snapshot() == before
    assert s.counts["duplicate"] == len(events)


def test_wire_format_matches_schema_and_round_trips():
    census, events = clean_stream(NET["H077"], hours=24, seed=3)
    for ev in events[:200]:
        jsonschema.validate(ev.to_wire(), SCHEMA)
        data, attrs = encode(ev)
        back = decode(data)
        assert back.event_id == ev.event_id and back.source_seq == ev.source_seq
        assert attrs["hospital_id"] == ev.hospital_id


def test_invalid_events_rejected():
    ev = Event("H001-ADT-1", "TRANSFER", "H001", 5, 0, 0, "H001-3W-01")
    with pytest.raises(InvalidEvent):
        ev.validate()                                   # transfer without from_bed_id
    with pytest.raises(InvalidEvent):
        Event("H002-ADT-1", "ADMIT", "H001", 5, 0, 0, "H001-3W-01", encounter_id="E-1").validate()
