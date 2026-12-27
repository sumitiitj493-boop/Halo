"""What a stored value looks like in Quorix.

Every key maps to a Record. I keep the timestamp and the node that
wrote it alongside the value, because when two replicas disagree I
need a way to pick a winner without asking anyone.

Winner = highest (timestamp, node_id). If two writes land in the
same millisecond, the node_id breaks the tie so every replica picks
the same winner. It's simple, and it works — the downside is that
unsynced clocks can order writes wrong. That's a known limitation,
I've noted it in docs/LIMITATIONS.md.

tombstone=True means "this key was deleted". I don't physically
remove deleted keys — more on why in store.py / the design doc.
"""
from __future__ import annotations

import time
from dataclasses import dataclass


def now_ts() -> int:
    # Wall clock in nanoseconds. Not a logical clock — I know that's
    # a simplification, but for LWW it keeps things understandable.
    return time.time_ns()


@dataclass
class Record:
    key: str
    value: str | None
    timestamp: int
    node_id: str
    tombstone: bool = False

    def version_key(self) -> tuple[int, str]:
        # Tuple comparison does exactly what I want: timestamp first,
        # node_id only when timestamps are equal.
        return (self.timestamp, self.node_id)

    def is_newer_than(self, other: "Record | None") -> bool:
        if other is None:
            return True
        return self.version_key() > other.version_key()

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "value": self.value,
            "timestamp": self.timestamp,
            "node_id": self.node_id,
            "tombstone": self.tombstone,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Record":
        return cls(
            key=d["key"],
            value=d.get("value"),
            timestamp=int(d["timestamp"]),
            node_id=d["node_id"],
            tombstone=bool(d.get("tombstone", False)),
        )


def resolve_latest(records: list[Record]) -> Record | None:
    """Pick the winning record out of a bunch of replica responses."""
    if not records:
        return None
    return max(records, key=lambda r: r.version_key())
