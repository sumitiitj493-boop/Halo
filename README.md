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

Some numbers I measured (run `make bench` to reproduce):

- Adding a 6th node reassigns **13.7%** of keys with consistent
  hashing vs **83.2%** with modulo hashing (theory: ~16.7% / ~83.3%)
- Key spread across nodes (10k keys): max-min gap drops from 2530
  with 1 virtual node to 329 with 200 virtual nodes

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

## What I know is missing

Static membership, last-write-wins only, strict quorum (no sloppy
quorum), repair only during reads, no live data migration, the log
grows forever (no compaction), and no auth/TLS — it's a trusted
local setup. I listed all of this honestly in
[docs/LIMITATIONS.md](docs/LIMITATIONS.md) along with how I'd fix
each one. Design notes are in [docs/design.md](docs/design.md).
