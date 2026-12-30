"""Quorum tests with fake replicas (no network needed).

I stub the coordinator's per-replica helpers to simulate healthy,
stale and dead replicas, then check:
  - W acks -> write succeeds even with one dead replica
  - fewer than W acks -> write fails (this is the 503 path)
  - R responses -> read succeeds and returns the newest version
  - fewer than R responses -> read fails
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from node.config import Config
from node.coordinator import Coordinator
from node.ring import HashRing
from node.store import Store
from node.version import Record

NODES = [f"node-{i}" for i in range(1, 6)]


def make_coordinator(tmp_path, dead=(), stale_value=None):
    cfg = Config(node_id="node-1", data_dir=str(tmp_path),
                 peers={n: f"http://{n}" for n in NODES},
                 replication_factor=3, read_quorum=2, write_quorum=2,
                 request_timeout=0.5)
    store = Store(tmp_path)
    ring = HashRing(NODES, vnodes=10)
    coord = Coordinator(cfg, store, ring)

    async def fake_write(node_id, record):
        if node_id in dead:
            return False
        return True

    async def fake_read(node_id, key):
        if node_id in dead:
            return None, False
        if stale_value is not None and node_id == "node-3":
            return Record(key=key, value=stale_value, timestamp=1,
                          node_id="node-3"), True
        return Record(key=key, value="fresh", timestamp=100,
                      node_id=node_id), True

    coord._write_to_replica = fake_write
    coord._read_from_replica = fake_read
    return coord


def find_key_with(coord, node_id):
    """Find a key whose replica set includes node_id."""
    for i in range(100):
        key = f"k:{i}"
        if node_id in coord.replicas_for(key):
            return key
    raise AssertionError(f"no key found with {node_id} as replica")


@pytest.mark.asyncio
async def test_write_succeeds_with_one_dead_replica(tmp_path):
    coord = make_coordinator(tmp_path, dead=("node-3",))
    key = find_key_with(coord, "node-3")
    res = await coord.write(key, "Headphones")
    assert res.ok is True
    assert res.acks == 2


@pytest.mark.asyncio
async def test_write_fails_when_quorum_unreachable(tmp_path):
    coord = make_coordinator(tmp_path)
    key = "cart:101"
    reps = coord.replicas_for(key)
    # Only one replica answers -> W=2 unreachable.
    coord._write_to_replica = lambda n, r: asyncio.sleep(0, result=(n == reps[0]))
    res = await coord.write(key, "x")
    assert res.ok is False
    assert res.acks == 1


@pytest.mark.asyncio
async def test_read_picks_latest_version(tmp_path):
    coord = make_coordinator(tmp_path, stale_value="old")
    key = find_key_with(coord, "node-3")
    res = await coord.read(key)
    assert res.ok is True
    assert res.record.value == "fresh"
    assert res.record.timestamp == 100


@pytest.mark.asyncio
async def test_read_fails_when_quorum_unreachable(tmp_path):
    coord = make_coordinator(tmp_path)
    key = "cart:101"
    reps = coord.replicas_for(key)
    coord._read_from_replica = lambda n, k: asyncio.sleep(
        0, result=(None, n == reps[0]))
    res = await coord.read(key)
    assert res.ok is False
    assert res.responses == 1


@pytest.mark.asyncio
async def test_quorum_validation(tmp_path):
    coord = make_coordinator(tmp_path)
    with pytest.raises(ValueError):
        await coord.write("k", "v", w=99)
    with pytest.raises(ValueError):
        await coord.read("k", r=0)


@pytest.mark.asyncio
async def test_read_quorum_returns_early_with_slow_replica(tmp_path):
    coord = make_coordinator(tmp_path)
    key = "early:1"
    reps = coord.replicas_for(key)
    slow_node = reps[-1]

    async def fake_read(node_id, k):
        if node_id == slow_node:
            await asyncio.sleep(0.4)
        return Record(key=k, value="ok", timestamp=100, node_id=node_id), True

    coord._read_from_replica = fake_read
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    res = await coord.read(key, r=2)
    elapsed = loop.time() - t0
    assert res.ok is True
    assert res.responses == 2
    assert elapsed < 0.25


@pytest.mark.asyncio
async def test_stale_local_coordinator_is_repaired(tmp_path):
    coord = make_coordinator(tmp_path)
    key = find_key_with(coord, "node-1")
    coord.store.apply_record(
        Record(key=key, value="stale", timestamp=10, node_id="node-1"))

    async def fake_read(node_id, k):
        if node_id == "node-1":
            return coord.store.get_record(k), True
        return Record(key=k, value="newer", timestamp=200, node_id=node_id), True

    coord._read_from_replica = fake_read
    res = await coord.read(key, r=3)
    assert res.ok is True
    assert res.record.value == "newer"
    assert coord.store.get_record(key).value == "newer"


@pytest.mark.asyncio
async def test_missing_local_record_is_repaired(tmp_path):
    coord = make_coordinator(tmp_path)
    key = find_key_with(coord, "node-1")
    assert coord.store.get_record(key) is None

    async def fake_read(node_id, k):
        if node_id == "node-1":
            return coord.store.get_record(k), True
        return Record(key=k, value="present", timestamp=150, node_id=node_id), True

    coord._read_from_replica = fake_read
    res = await coord.read(key, r=3)
    assert res.ok is True
    assert res.record.value == "present"
    assert coord.store.get_record(key).value == "present"


@pytest.mark.asyncio
async def test_stale_write_is_idempotent_under_lww(tmp_path):
    coord = make_coordinator(tmp_path)
    key = "lww:1"
    newer = Record(key=key, value="new", timestamp=200, node_id="node-2")
    older = Record(key=key, value="old", timestamp=100, node_id="node-1")
    coord.store.apply_record(newer)
    kept = coord.store.apply_record(older)
    assert kept.value == "new"
    assert kept.timestamp == 200
    assert coord.store.get_record(key).value == "new"


@pytest.mark.asyncio
async def test_read_quorum_timeout_returns_failure(tmp_path):
    cfg = Config(node_id="node-1", data_dir=str(tmp_path),
                 peers={n: f"http://{n}" for n in NODES},
                 replication_factor=3, read_quorum=2, write_quorum=2,
                 request_timeout=0.05)
    coord = Coordinator(cfg, Store(tmp_path), HashRing(NODES, vnodes=10))

    async def slow_read(node_id, k):
        await asyncio.sleep(0.3)
        return Record(key=k, value="late", timestamp=100, node_id=node_id), True

    coord._read_from_replica = slow_read
    res = await coord.read("timeout:1", r=2)
    assert res.ok is False
    assert res.responses == 0


@pytest.mark.asyncio
async def test_tombstone_repairs_stale_local_replica(tmp_path):
    coord = make_coordinator(tmp_path)
    key = find_key_with(coord, "node-1")
    coord.store.apply_record(
        Record(key=key, value="alive", timestamp=10, node_id="node-1"))

    async def fake_read(node_id, k):
        if node_id == "node-1":
            return coord.store.get_record(k), True
        return Record(key=k, value=None, timestamp=300,
                      node_id=node_id, tombstone=True), True

    coord._read_from_replica = fake_read
    res = await coord.read(key, r=3)
    assert res.ok is True
    assert res.record.tombstone is True
    assert coord.store.get_record(key).tombstone is True
    assert coord.store.get(key) is None
