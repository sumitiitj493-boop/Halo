"""Read repair tests: the newest version wins, stale/missing
responders get flagged for repair, and a tombstone beats an old
value (so deleted keys stay deleted)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from node.repair import find_stale
from node.version import Record, resolve_latest


def test_resolve_latest_picks_max_version():
    recs = [
        Record("k", "v1", 100, "node-1"),
        Record("k", "v2", 200, "node-2"),
        Record("k", "v0", 50, "node-3"),
    ]
    assert resolve_latest(recs).value == "v2"


def test_find_stale_identifies_old_and_missing():
    winner = Record("k", "v2", 200, "node-2")
    responses = [
        ("http://node-1", Record("k", "v2", 200, "node-2")),  # up to date
        ("http://node-2", Record("k", "v1", 100, "node-1")),  # stale
        ("http://node-3", None),                               # missing
    ]
    stale = find_stale(responses, winner)
    stale_urls = [u for u, _ in stale]
    assert "http://node-2" in stale_urls
    assert "http://node-3" in stale_urls
    assert "http://node-1" not in stale_urls


def test_tombstone_beats_stale_value():
    tomb = Record("k", None, 300, "node-1", tombstone=True)
    stale = Record("k", "zombie", 100, "node-2")
    winner = resolve_latest([tomb, stale])
    assert winner.tombstone is True
