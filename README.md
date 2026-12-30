# QUORIX

A fault-tolerant distributed key-value store, inspired by Dynamo.

> Distribute intelligently. Replicate reliably. Survive failures.

I built Quorix to understand how distributed databases actually work
under the hood — not to replace Redis or Cassandra. Data is spread
across 5 nodes with consistent hashing, every key is copied to 3
nodes, and reads/writes use tunable quorums so the system keeps
working when nodes go down. I also added read repair, tombstones
for deletes, and a chaos setup where I kill real containers and
measure what happens.

**Developer:** Sumit Kumar — IIT Jodhpur
**Stack:** Python · FastAPI · asyncio · httpx · Docker Compose · pytest · Matplotlib

---

## Running it

### Docker cluster (5 nodes)

```bash
docker compose up -d --build
curl http://127.0.0.1:8001/health
```

Nodes are on host ports 8001–8005 (node-1 … node-5). Any node can
take any request — there's no special coordinator.

### Single node, no Docker

```bash
pip install -r requirements.txt          # runtime only
pip install -r requirements-dev.txt      # + pytest/matplotlib for tests & benchmarks
make local        # http://127.0.0.1:8001
```

If `pip install` is very slow (PyPI can be slow from some networks),
create a `docker-compose.override.yml` with a mirror build arg —
see the example in the repo root. That file is gitignored.

## Trying it out

```bash
# Write through node-1 (replicated to 3 nodes)
curl -X PUT http://127.0.0.1:8001/kv/cart:101 \
  -H 'Content-Type: application/json' \
  -d '{"value":"Headphones, Mouse"}'

# Read the same key through node-3 — proves replication
curl http://127.0.0.1:8003/kv/cart:101

# Which nodes own this key?
curl "http://127.0.0.1:8001/cluster/ring?key=cart:101"

# Cluster health
curl http://127.0.0.1:8001/cluster/status

# Delete (writes a tombstone, doesn't physically remove the key)
curl -X DELETE http://127.0.0.1:8001/kv/cart:101

# Strictest quorum for one request
curl "http://127.0.0.1:8001/kv/cart:101?r=3&w=3"
```

## Killing a node

```bash
docker compose stop node-3        # 1 replica down
curl http://127.0.0.1:8001/kv/cart:101   # still works (R=2, W=2)

docker compose stop node-4        # 2 replicas down
# Keys stored on {node-3, node-4} now return 503. Other keys still work.

docker compose start node-3 node-4  # recovery — data is intact (volumes)
```

## Tests and benchmarks

```bash
make test        # pytest: store, ring, quorum, repair
make bench       # 100k-key reassignment + vnode balance
python -m tools.bench live --ops 500   # latency/throughput vs running cluster
```

Some numbers I measured (run `make bench` to reproduce; full tables in [docs/results/benchmarks.md](docs/results/benchmarks.md)):

- **Consistent hashing (100k keys, 5 → 6 nodes, 10 seeds):**
  mean **16.82%** reassigned (range 15.17%–19.09%) vs **83.47%** with modulo hashing (theory: ~16.67% / ~83.33%)
- **Virtual-node balance (10k keys):** max-min gap drops from 2530 (1 vnode) to 329 (200 vnodes)
- **Availability — predicted vs measured (5-node local cluster, N=3, 200 keys/config):**
  - 1 node down: `(R=2, W=2)` **100%** W / **100%** R; `(R=1, W=3)` **39.0%** W / **100%** R (predicted ~40% W)
  - 2 nodes down: `(R=1, W=1)` **100%** W / **100%** R; `(R=2, W=2)` **70.0%** W / **70.0%** R (predicted ~70%); `(R=3, W=3)` **7.0%** W / **7.0%** R (predicted ~10%)
- **Latency (median of 3 runs, 200 ops/run, local cluster):** `(R=2, W=2)` write P50 **4.74 ms** / P99 **7.67 ms**, read P50 **4.67 ms** / P99 **8.75 ms**
- **Stale reads (100 fresh keys/config, healthy cluster, no delay):** `(R=1, W=1)` **5 stale reads in 100 trials**; `(1,3)`, `(3,1)`, and `(2,2)` **0 stale reads in 100 trials** *(not a proof of strong consistency)*

## Layout

```
quorix/
├── node/          # the database itself
│   ├── app.py         # FastAPI: client + internal endpoints
│   ├── config.py      # env-driven per-node config
│   ├── store.py       # append-only-log storage engine
│   ├── ring.py        # consistent hashing + virtual nodes
│   ├── coordinator.py # quorum read/write orchestration
│   ├── replication.py # async replica RPC
│   ├── repair.py      # read repair
│   └── version.py     # records, LWW, tombstones
├── tools/         # bench.py · chaos.py · plot.py
├── tests/         # test_store · test_ring · test_quorum · test_repair
├── docs/          # design.md · LIMITATIONS.md · results/
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── README.md
```

## Configuration

All config is environment variables (set per node in docker-compose.yml):

| Variable | Default | What it does |
|---|---|---|
| `NODE_ID` | `node-1` | This node's identity |
| `NODE_PORT` | `8001` | Listen port |
| `DATA_DIR` | `./data/<node>` | Where the append-only log lives |
| `PEERS` | — | `node-1:http://…,node-2:http://…` (unset = standalone mode) |
| `VNODES` | `150` | Virtual nodes per physical node |
| `REPLICATION_FACTOR` | `3` | N — copies per key |
| `READ_QUORUM` / `WRITE_QUORUM` | `2` / `2` | R / W |
| `REQUEST_TIMEOUT` | `2.0` | Seconds to wait for one replica |
| `FSYNC` | `false` | fsync every log append |
| `INJECT_DELAY_MS` | `0` | Fake a slow replica (chaos hook) |

## Design Trade-offs and Limitations

Quorix focuses on distributed storage, replication, quorum-based
consistency, and fault tolerance.

The current implementation uses static cluster membership,
last-write-wins conflict resolution, strict quorums, and
read-triggered repair. Dynamic membership, online rebalancing,
background anti-entropy, log compaction, and authentication are
outside the current implementation scope.

For detailed limitations, failure scenarios, and proposed
improvements, see [docs/LIMITATIONS.md](docs/LIMITATIONS.md).
Architectural decisions are documented in
[docs/design.md](docs/design.md).
