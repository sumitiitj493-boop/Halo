# Quorix — design notes

Why I built it this way, and what I deliberately left out.

## The basic idea

Instead of one database server (which is a single point of failure
and a capacity bottleneck), Quorix spreads data over 5 nodes and
keeps 3 copies of every key. If a node dies, the copies on the
other nodes keep the data available — as long as enough of them
answer.

There's no dedicated coordinator node. Whichever node gets a
request coordinates it. A dedicated coordinator would just move
the single point of failure somewhere else.

## Storage

Each node keeps a dict in RAM for fast reads, plus an append-only
log on disk. Every write is appended to the log and flushed
*before* it goes into the dict, so a process crash won't lose an
acknowledged write. With the default `FSYNC=false`, `flush()` alone
does not guarantee persistence across an OS crash or power failure —
set `FSYNC=true` when physical disk durability is required. On restart,
the log is replayed to rebuild the dict. Replay uses the same "newer
wins" rule as live writes, so a duplicated log line can't roll a value
backwards.

In Docker, each node's DATA_DIR is a volume — otherwise the data
would die with the container.

## Placement: consistent hashing

Keys and nodes go on a ring via SHA-256. Python's built-in
`hash()` won't work because it changes between processes — every
node has to agree on where a key lives.

Replicas for a key = first 3 distinct nodes clockwise from the
key's position. Each physical node gets 150 virtual positions on
the ring so keys spread evenly instead of clumping on whichever
node got a lucky spot.

When a 6th node joins, about 1/6 of keys move (vs 5/6 with
`hash % num_nodes`). I measured this with 100k keys — see README.

## Quorums

- N = 3 (copies per key)
- W = how many replicas must ACK a write before it succeeds
- R = how many replicas must answer a read before it succeeds

Writes return as soon as W ACKs arrive. The slow replica keeps
writing in the background — cancelling it could lose the only
copy that landed.

Reads collect R responses (a "don't have it" counts as a
response), pick the newest version, and repair any responder
that's behind.

If quorum isn't reached, the client gets 503. Note: a 503 write
may still have been applied by some replicas. That's inherent to
quorum systems and worth knowing.

| R | W | What happens |
|---|---|---|
| 1 | 1 | Fastest, but reads can be stale |
| 1 | 3 | Fast reads, writes need all 3 replicas |
| 2 | 2 | Balanced — quorums overlap |
| 3 | 1 | Fast writes, reads need all 3 |
| 3 | 3 | Strictest — any replica loss fails ops |

With R + W > N, a read quorum and a write quorum always share at
least one replica, so the read can see the latest acknowledged
write. I want to be careful here: that's *not* the same as strong
consistency. Concurrent writes and clock skew can still produce
surprises. I don't claim linearizability anywhere.

## Conflicts: last-write-wins

Each record carries (timestamp, node_id). Highest wins; node_id
breaks ties deterministically. Simple and predictable, but if two
clocks disagree, a write that happened later in real time can
lose. Vector clocks would fix this — future work.

Note on write acknowledgements: under LWW, a replica applies writes
idempotently and returns an ACK even if the incoming record has an
older timestamp and loses to the stored value. An ACK therefore
means the replica received and processed the write without error,
not that the incoming value necessarily became the latest stored
value.

## Deletes: tombstones

DELETE doesn't remove the key. It writes a newer record marked
as deleted. If it physically removed the key, an old copy on an
offline replica could come back during read repair and resurrect
the data. The tombstone stops that.

## Failures and CAP

I inject failures by actually stopping containers
(`docker compose stop`), not by mocking. Quorix isn't simply "AP"
or "CP" — it depends on the (R, W) you configure. Low quorums
keep more requests succeeding but may serve stale data. High
quorums reject more requests when replicas are down. I measure
the actual success rates instead of labelling the system.

## What I left out (on purpose)

Static membership, LWW only, strict quorum, repair only on
reads, no live migration, unbounded log, no auth/TLS. Full list
with possible fixes: [LIMITATIONS.md](LIMITATIONS.md).
