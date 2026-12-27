.PHONY: up down restart test bench logs clean local

up:            # start the 5-node cluster
	docker compose up -d --build

down:          # stop the cluster (data stays in ./data)
	docker compose down

restart: down up

test:          # run the test suite
	python -m pytest tests/ -v

bench:         # hashing + vnode benchmarks (no cluster needed)
	python -m tools.bench hashing --keys 100000
	python -m tools.bench vnodes

logs:
	docker compose logs -f

clean:         # stop cluster AND wipe all stored data
	docker compose down -v
	rm -rf data/node-*

local:         # run one node locally (no Docker) on :8001
	uvicorn node.app:app --port 8001 --reload
