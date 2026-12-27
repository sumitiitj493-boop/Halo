"""Consistent hashing — decides which nodes own which keys.

I put keys and nodes on one big ring using SHA-256. (Python's
built-in hash() gives different results in different processes, so
it can't be used here — every node has to agree on the placement.)

To find a key's replicas I walk clockwise from the key's position
and collect the first N distinct physical nodes.

Virtual nodes: instead of one spot per server, each server gets
`vnodes` spots (150 by default). Without them, one unlucky server
can end up owning way too many keys. With 150, the load spreads
out much more evenly. Virtual nodes only affect placement — they
are NOT extra copies of the data.

When a 6th node joins, only ~1/6 of keys change owner instead of
~5/6 with plain modulo hashing. I measured this with 100k keys in
tools/bench.py — the numbers are in the README.
"""
from __future__ import annotations

import bisect
import hashlib


def _hash(token: str) -> int:
    # First 8 bytes of SHA-256 as an int -> 64-bit ring position.
    digest = hashlib.sha256(token.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


class HashRing:
    def __init__(self, node_ids: list[str], vnodes: int = 150):
        if not node_ids:
            raise ValueError("HashRing needs at least one node")
        if vnodes < 1:
            raise ValueError("vnodes must be >= 1")
        self.node_ids = list(node_ids)
        self.vnodes = vnodes
        self._ring: list[tuple[int, str]] = []  # sorted (position, node)
        for node in self.node_ids:
            for i in range(vnodes):
                pos = _hash(f"{node}#{i}")
                self._ring.append((pos, node))
        self._ring.sort()
        self._positions = [p for p, _ in self._ring]

    # ------------------------------------------------------------------
    def _successor_index(self, key: str) -> int:
        pos = _hash(key)
        idx = bisect.bisect_left(self._positions, pos)
        if idx == len(self._ring):
            idx = 0  # walked off the end — wrap around
        return idx

    def get_replicas(self, key: str, n: int = 3) -> list[str]:
        """First N distinct physical nodes clockwise from the key."""
        n = min(n, len(self.node_ids))
        start = self._successor_index(key)
        replicas: list[str] = []
        seen: set[str] = set()
        i = start
        for _ in range(len(self._ring)):
            node = self._ring[i][1]
            if node not in seen:
                seen.add(node)
                replicas.append(node)
                if len(replicas) == n:
                    break
            i = (i + 1) % len(self._ring)
        return replicas

    def get_primary(self, key: str) -> str:
        return self.get_replicas(key, n=1)[0]

    # ------------------------------------------------------------------
    def distribution(self, keys: list[str], n: int = 3) -> dict[str, int]:
        """How many keys each node owns as primary (balance check)."""
        counts = {node: 0 for node in self.node_ids}
        for k in keys:
            counts[self.get_primary(k)] += 1
        return counts

    def replica_distribution(self, keys: list[str], n: int = 3) -> dict[str, int]:
        """How many replica copies each node stores in total."""
        counts = {node: 0 for node in self.node_ids}
        for k in keys:
            for node in self.get_replicas(k, n=n):
                counts[node] += 1
        return counts

    def __len__(self) -> int:
        return len(self._ring)


def modulo_owner(key: str, node_ids: list[str]) -> str:
    """Plain hash % num_nodes. Only used as a baseline in benchmarks."""
    return node_ids[_hash(key) % len(node_ids)]


def reassignment_fraction(keys: list[str], old_nodes: list[str],
                          new_nodes: list[str], vnodes: int = 150,
                          use_ring: bool = True) -> float:
    """Fraction of keys whose primary owner changes when the cluster
    grows from old_nodes to new_nodes."""
    if not keys:
        return 0.0
    changed = 0
    if use_ring:
        old_ring = HashRing(old_nodes, vnodes=vnodes)
        new_ring = HashRing(new_nodes, vnodes=vnodes)
        for k in keys:
            if old_ring.get_primary(k) != new_ring.get_primary(k):
                changed += 1
    else:
        for k in keys:
            if modulo_owner(k, old_nodes) != modulo_owner(k, new_nodes):
                changed += 1
    return changed / len(keys)
