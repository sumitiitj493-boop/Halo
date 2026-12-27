"""Hash ring tests: placement is deterministic, replicas are always
3 distinct nodes, load stays balanced, and adding a node moves far
fewer keys than modulo hashing would."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from node.ring import HashRing, reassignment_fraction

NODES5 = [f"node-{i}" for i in range(1, 6)]
NODES6 = NODES5 + ["node-6"]


def test_deterministic():
    ring = HashRing(NODES5, vnodes=150)
    assert ring.get_replicas("cart:101") == ring.get_replicas("cart:101")


def test_distinct_replicas():
    ring = HashRing(NODES5, vnodes=150)
    for i in range(200):
        reps = ring.get_replicas(f"key:{i}", n=3)
        assert len(reps) == 3
        assert len(set(reps)) == 3, f"duplicate replica for key:{i}: {reps}"


def test_primary_is_first_replica():
    ring = HashRing(NODES5, vnodes=150)
    for i in range(50):
        k = f"k:{i}"
        assert ring.get_primary(k) == ring.get_replicas(k, n=1)[0]


def test_distribution_reasonably_balanced():
    ring = HashRing(NODES5, vnodes=150)
    keys = [f"key:{i}" for i in range(10_000)]
    counts = ring.distribution(keys)
    total = sum(counts.values())
    for node, c in counts.items():
        share = c / total
        # With 150 vnodes no node should own <10% or >30% of keys.
        assert 0.10 <= share <= 0.30, f"{node} owns {share:.1%} of keys"


def test_consistent_hashing_reassigns_less_than_modulo():
    keys = [f"key:{i}" for i in range(20_000)]
    ring_frac = reassignment_fraction(keys, NODES5, NODES6, vnodes=150, use_ring=True)
    mod_frac = reassignment_fraction(keys, NODES5, NODES6, use_ring=False)
    # Theory: ring ~1/6 = 16.7%, modulo ~5/6 = 83.3%.
    assert 0.05 < ring_frac < 0.35, f"ring reassignment {ring_frac:.1%}"
    assert 0.70 < mod_frac < 0.95, f"modulo reassignment {mod_frac:.1%}"
    assert ring_frac < mod_frac


def test_more_vnodes_more_balanced():
    keys = [f"key:{i}" for i in range(10_000)]
    def spread(vnodes):
        counts = HashRing(NODES5, vnodes=vnodes).distribution(keys)
        vals = list(counts.values())
        return max(vals) - min(vals)
    assert spread(200) <= spread(1)
