"""Quorum logic — the heart of Quorix.

There's no special coordinator node. Whichever node receives a
client request becomes the coordinator for that request. That way
the coordinator itself can't be a single point of failure.

Write (PUT / DELETE):
  1. Find the N replicas for the key from the hash ring.
  2. Send the record to all of them at once.
  3. As soon as W of them ACK, tell the client "done". The slow
     ones keep writing in the background — I never cancel them,
     because a cancelled write might be the only copy that landed.
  4. If fewer than W ACK in time -> 503. Careful: 503 doesn't mean
     "nothing was written". Some replicas may have applied it.

Read (GET):
  1. Ask all N replicas at once.
  2. Wait for R responses. A "don't have it" (404) still counts as
     a response — the replica answered, it just doesn't have the key.
  3. Winner = newest record among the responses (LWW).
  4. Any responder that's behind gets repaired with the winner.
  5. Fewer than R responses -> 503. R responses but no record -> 404.

Why R + W > N matters: if the read quorum and write quorum must
overlap on at least one replica, the read can see the latest
acknowledged write. With N=3, R=2, W=2 that holds. But it's not
full strong consistency — concurrent writes and clock skew can
still surprise you. I explain this properly in docs/design.md.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .config import Config
from .replication import ReplicaClient, spawn_background
from .repair import find_stale, schedule_repairs
from .ring import HashRing
from .store import Store
from .version import Record, now_ts, resolve_latest


@dataclass
class WriteResult:
    ok: bool
    acks: int
    needed: int
    replicas: list[str]


@dataclass
class ReadResult:
    ok: bool            # did we reach the read quorum?
    record: Record | None  # winning record (could be a tombstone)
    responses: int
    needed: int
    replicas: list[str]


class Coordinator:
    def __init__(self, config: Config, store: Store, ring: HashRing,
                 client: ReplicaClient | None = None):
        self.config = config
        self.store = store
        self.ring = ring
        self.client = client or ReplicaClient(timeout=config.request_timeout)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def replicas_for(self, key: str) -> list[str]:
        return self.ring.get_replicas(key, n=self.config.effective_n)

    async def _write_to_replica(self, node_id: str, record: Record) -> bool:
        if node_id == self.config.node_id:
            # Writing to myself — no HTTP round-trip needed.
            self.store.apply_record(record)
            return True
        base = self.config.peers[node_id]
        return await self.client.put_record(
            base, record, delay_ms=self.config.inject_delay_ms)

    async def _read_from_replica(self, node_id: str, key: str):
        if node_id == self.config.node_id:
            return self.store.get_record(key), True
        base = self.config.peers[node_id]
        return await self.client.get_record_ex(
            base, key, delay_ms=self.config.inject_delay_ms)

    # ------------------------------------------------------------------
    # Write path
    # ------------------------------------------------------------------
    async def write(self, key: str, value: str | None,
                    tombstone: bool = False,
                    r: int | None = None, w: int | None = None) -> WriteResult:
        """Replicate a PUT (tombstone=False) or DELETE (tombstone=True)."""
        _r, w = self.config.validate_quorums(r, w)
        record = Record(key=key, value=value, timestamp=now_ts(),
                        node_id=self.config.node_id, tombstone=tombstone)
        replicas = self.replicas_for(key)

        tasks = {asyncio.create_task(self._write_to_replica(n, record)): n
                 for n in replicas}
        acks = 0
        pending = set(tasks.keys())
        # Wait until W acks arrive, or everything settles / times out.
        while pending and acks < w:
            done, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED,
                timeout=self.config.request_timeout)
            for t in done:
                if t.result():
                    acks += 1
        # Stragglers finish in the background. Never cancel them.
        for t in pending:
            spawn_background(_await_task(t))
        return WriteResult(ok=acks >= w, acks=acks, needed=w, replicas=replicas)

    # ------------------------------------------------------------------
    # Read path
    # ------------------------------------------------------------------
    async def read(self, key: str, r: int | None = None,
                   w: int | None = None) -> ReadResult:
        r, _w = self.config.validate_quorums(r, w)
        replicas = self.replicas_for(key)

        tasks = {asyncio.create_task(self._read_from_replica(n, key)): n
                 for n in replicas}
        responded: list[tuple[str, Record | None]] = []
        records: list[Record] = []
        pending = set(tasks.keys())

        # Return as soon as R replicas respond; slow ones finish in the background.
        while pending and len(responded) < r:
            done, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED,
                timeout=self.config.request_timeout)
            if not done:
                break
            for t in done:
                node_id = tasks[t]
                try:
                    rec, ok = t.result()
                except Exception:
                    continue
                if ok:
                    base = (self.config.peers[node_id]
                            if node_id != self.config.node_id else "self")
                    responded.append((base, rec))
                    if rec is not None:
                        records.append(rec)

        for t in pending:
            spawn_background(_await_task(t))

        if len(responded) < r:
            return ReadResult(ok=False, record=None,
                              responses=len(responded), needed=r,
                              replicas=replicas)

        winner = resolve_latest(records)
        if winner is not None:
            # Repair stale responders, including this node if it is behind.
            remote_stale = []
            for base, rec in responded:
                if rec is None or winner.is_newer_than(rec):
                    if base == "self":
                        self.store.apply_record(winner)
                    else:
                        remote_stale.append((base, rec))
            if remote_stale:
                schedule_repairs(self.client, remote_stale, winner)

        return ReadResult(ok=True, record=winner,
                          responses=len(responded), needed=r,
                          replicas=replicas)


async def _await_task(task: asyncio.Task) -> None:
    try:
        await task
    except Exception:
        pass
