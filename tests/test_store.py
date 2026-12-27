"""Storage engine tests: put/get/delete, LWW ordering, tombstones,
and making sure data survives a restart."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from node.store import Store


def test_put_get(tmp_path):
    s = Store(tmp_path)
    s.put("user:101", "Sumit", timestamp=100, node_id="node-1")
    assert s.get("user:101") == "Sumit"
    assert s.get("missing") is None


def test_overwrite_and_lww(tmp_path):
    s = Store(tmp_path)
    s.put("k", "v1", timestamp=100, node_id="node-1")
    s.put("k", "v2", timestamp=200, node_id="node-2")
    assert s.get("k") == "v2"
    # An older write arriving late must not roll the value back.
    s.put("k", "stale", timestamp=150, node_id="node-3")
    assert s.get("k") == "v2"


def test_tie_break_by_node_id(tmp_path):
    s = Store(tmp_path)
    s.put("k", "from-node-1", timestamp=100, node_id="node-1")
    s.put("k", "from-node-2", timestamp=100, node_id="node-2")
    # Same timestamp -> higher node_id wins, same result everywhere.
    assert s.get("k") == "from-node-2"


def test_delete_tombstone(tmp_path):
    s = Store(tmp_path)
    s.put("k", "v", timestamp=100, node_id="node-1")
    s.delete("k", timestamp=200, node_id="node-1")
    assert s.get("k") is None
    rec = s.get_record("k")
    assert rec is not None and rec.tombstone is True
    # A stale copy from another replica must not resurrect the key.
    s.put("k", "zombie", timestamp=150, node_id="node-2")
    assert s.get("k") is None


def test_persistence_replay(tmp_path):
    s = Store(tmp_path)
    s.put("a", "1", timestamp=100, node_id="node-1")
    s.put("b", "2", timestamp=101, node_id="node-1")
    s.delete("a", timestamp=102, node_id="node-1")
    s.close()

    # New Store over the same directory = container restart.
    s2 = Store(tmp_path)
    assert s2.get("a") is None
    assert s2.get("b") == "2"
    assert s2.get_record("a").tombstone is True
    s2.close()


def test_stats(tmp_path):
    s = Store(tmp_path)
    s.put("a", "1", timestamp=1, node_id="n")
    s.delete("a", timestamp=2, node_id="n")
    st = s.stats()
    assert st["total_records"] == 1
    assert st["live_keys"] == 0
    assert st["tombstones"] == 1
