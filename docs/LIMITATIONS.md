# Limitations — what Quorix doesn't do yet

I wrote these down so nobody (including me) mistakes Quorix for a
production database. Each one has a known fix; I just didn't build
all of them.

| Limitation | What it means | How I'd fix it |
|---|---|---|
| Static membership | Nodes can't join/leave at runtime | Gossip-based membership |
| Last-write-wins only | Concurrent updates can lose data; skewed clocks misorder writes | Version vectors / hybrid logical clocks |
| Strict quorum | Ops fail when fewer than W/R replicas answer, even if the data exists elsewhere | Sloppy quorum + hinted handoff |
| Repair only during reads | A stale replica that never gets read stays stale | Merkle-tree anti-entropy |
| No live migration | Membership changes don't move existing data | Dynamic rebalancing |
| Unbounded log | Disk use and restart time keep growing | Log compaction / snapshots |
| No linearizability | R+W>N gives overlap, not strict ordering | Version-vector reads, or Raft/Paxos for a strict mode |
| Single-host benchmarks | Closed-loop load generator understates tail latency during stalls (coordinated omission), and single-host runs have no real clock skew so LWW was not tested under skew | Open-loop load generator + multi-host clock-skew tests |
| Trusted local setup | No auth, no TLS | Authentication, authorization, TLS |
| Single-key ops only | No multi-key transactions | Atomic multi-key batches (future) |

## Checklist

- [x] Storage engine with append-only log + crash recovery
- [x] Consistent hashing with virtual nodes
- [x] N=3 replication with tunable R/W quorums
- [x] Last-write-wins + tombstones
- [x] Read repair
- [x] Failure injection (container stop, delays, recovery)
- [x] Benchmarks: reassignment, balance, P50/P95/P99, throughput, availability, stale reads
- [x] Tests: store, ring, quorum, repair
- [ ] Measured results committed to `docs/results/`
- [ ] Demo recording
