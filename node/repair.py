"""Read repair — fixing stale replicas when I happen to notice them.

Scenario: a replica was offline during a write, so it missed the
new value. When it comes back, its copy is stale. I can't fix it
until I read that key again — but when I do, the read collects
responses from R replicas, picks the newest version, and pushes
that version to any responder that's behind.

It's best-effort: if the repair write fails, the read still
succeeded, and the next read will try again.

Known gap: a stale replica that never gets read stays stale
forever. Production systems use anti-entropy (Merkle trees) for
that. I left it out on purpose — see docs/LIMITATIONS.md.
"""
from __future__ import annotations

from .replication import ReplicaClient, spawn_background
from .version import Record


async def repair_replica(client: ReplicaClient, base_url: str,
                         winner: Record, delay_ms: int = 0) -> bool:
    """Push the winning record to one stale replica."""
    return await client.put_record(base_url, winner, delay_ms=delay_ms)


def schedule_repairs(client: ReplicaClient,
                     stale: list[tuple[str, Record | None]],
                     winner: Record) -> None:
    """Fire-and-forget repairs for every stale replica that responded.

    `stale` is (base_url, current_record_or_None) pairs — None means
    the replica responded but doesn't have the key at all.
    """
    for base_url, _current in stale:
        spawn_background(repair_replica(client, base_url, winner))


def find_stale(responses: list[tuple[str, Record | None]],
               winner: Record) -> list[tuple[str, Record | None]]:
    """Which responding replicas are behind the winner?"""
    stale = []
    for base_url, rec in responses:
        if rec is None or winner.is_newer_than(rec):
            stale.append((base_url, rec))
    return stale
