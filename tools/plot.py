"""Turn benchmark numbers into charts (matplotlib).

Give it a JSON blob with the measured results and it writes PNGs
into docs/results/. I fill in the real numbers after running the
experiments — no made-up data in the repo.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "results"


def plot_quorum_latency(results: dict, out: Path = OUT) -> Path:
    """Bar chart: P50/P99 latency per (R, W) configuration."""
    labels = list(results.keys())
    p50 = [results[k]["p50_ms"] for k in labels]
    p99 = [results[k]["p99_ms"] for k in labels]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    x = range(len(labels))
    ax.bar([i - 0.2 for i in x], p50, width=0.4, label="P50")
    ax.bar([i + 0.2 for i in x], p99, width=0.4, label="P99")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_ylabel("latency (ms)"); ax.set_title("Quorix: quorum config vs latency")
    ax.legend(); fig.tight_layout()
    path = out / "quorum_latency.png"
    fig.savefig(path, dpi=150)
    return path


def plot_failure_tolerance(results: dict, out: Path = OUT) -> Path:
    """Line chart: write availability vs failed replicas per W."""
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for w, series in results.items():
        xs = [int(k) for k in series.keys()]
        ys = [series[k] for k in series.keys()]
        ax.plot(xs, ys, marker="o", label=f"W={w}")
    ax.set_xlabel("failed replicas (of N=3)")
    ax.set_ylabel("write success rate (%)")
    ax.set_title("Quorix: failure tolerance by write quorum")
    ax.set_ylim(0, 105); ax.legend(); fig.tight_layout()
    path = out / "failure_tolerance.png"
    fig.savefig(path, dpi=150)
    return path


if __name__ == "__main__":
    data = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    print("Usage: python -m tools.plot '<json>' — see docs/results/README")
    print(f"Output dir: {OUT}")
