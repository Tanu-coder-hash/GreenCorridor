from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

REPORT_PATH = Path("docs/experiment_report.json")
OUT_DIR = Path("docs/figures")
FREE_FLOW_S = 1200.0 / 13.89

DEMANDS = ["low", "med", "high"]
SERIES = [
    ("fixed|none", "Fixed (no priority)"),
    ("fixed|coordinated", "Fixed + coordinated"),
    ("queue|none", "Queue (no priority)"),
    ("queue|coordinated", "Queue + coordinated"),
    ("dqn|none", "DQN (no priority)"),
    ("dqn|coordinated", "DQN + coordinated"),
]


def plot_metric(report: dict, metric_key: str, ylabel: str, title: str, out_name: str, ref_line: float | None = None) -> None:
    agg = report["aggregates"]
    x = np.arange(len(DEMANDS))
    width = 0.13

    fig, ax = plt.subplots(figsize=(10, 5.2))
    for i, (suffix, label) in enumerate(SERIES):
        means = [agg[f"{d}|{suffix}"][metric_key]["mean"] or 0.0 for d in DEMANDS]
        stds = [agg[f"{d}|{suffix}"][metric_key]["std"] or 0.0 for d in DEMANDS]
        offset = (i - (len(SERIES) - 1) / 2) * width
        ax.bar(x + offset, means, width, yerr=stds, capsize=2.5, label=label)

    if ref_line is not None:
        ax.axhline(ref_line, color="black", linestyle="--", linewidth=1.2, label=f"Free-flow limit ({ref_line:.1f} s)")

    ax.set_xticks(x)
    ax.set_xticklabels([d.upper() for d in DEMANDS])
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(ncol=2, fontsize=8.5, frameon=True)
    fig.tight_layout()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / out_name
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    print(f"Saved {out_path}")


def main() -> None:
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    plot_metric(
        report,
        "amb_travel_time_s",
        "Mean ambulance travel time (s)",
        "GreenCorridor: Ambulance Travel Time by Demand & Controller (10 seeds)",
        "amb_travel_time.png",
        ref_line=FREE_FLOW_S,
    )
    plot_metric(
        report,
        "avg_vehicle_wait_s",
        "Mean regular vehicle wait (s)",
        "GreenCorridor: Regular Vehicle Wait Time by Demand & Controller (10 seeds)",
        "avg_vehicle_wait.png",
    )


if __name__ == "__main__":
    main()
