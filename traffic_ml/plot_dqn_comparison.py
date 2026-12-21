from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

V1_PATH = Path("docs/experiment_report.json")
V2_PATH = Path("docs/experiment_report_dqn_v2.json")
OUT_PATH = Path("docs/figures/dqn_v1_vs_v2.png")
FREE_FLOW_S = 1200.0 / 13.89

DEMANDS = ["low", "med", "high"]
SERIES = [
    ("v1", "fixed|coordinated", "Fixed + coord"),
    ("v1", "queue|coordinated", "Queue + coord"),
    ("v1", "dqn|none", "DQN v1 (none)"),
    ("v2", "dqn|none", "DQN v2 (none)"),
    ("v1", "dqn|coordinated", "DQN v1 + coord"),
    ("v2", "dqn|coordinated", "DQN v2 + coord"),
]


def main() -> None:
    agg = {
        "v1": json.loads(V1_PATH.read_text(encoding="utf-8"))["aggregates"],
        "v2": json.loads(V2_PATH.read_text(encoding="utf-8"))["aggregates"],
    }
    x = np.arange(len(DEMANDS))
    width = 0.13

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.2))
    panels = [
        ("amb_travel_time_s", "Mean ambulance travel time (s)", "Ambulance Travel Time", FREE_FLOW_S),
        ("avg_vehicle_wait_s", "Mean regular vehicle wait (s)", "Regular Vehicle Wait Time", None),
    ]
    for ax, (metric, ylabel, title, ref_line) in zip(axes, panels):
        for i, (src, suffix, label) in enumerate(SERIES):
            means = [agg[src][f"{d}|{suffix}"][metric]["mean"] or 0.0 for d in DEMANDS]
            stds = [agg[src][f"{d}|{suffix}"][metric]["std"] or 0.0 for d in DEMANDS]
            offset = (i - (len(SERIES) - 1) / 2) * width
            ax.bar(x + offset, means, width, yerr=stds, capsize=2.2, label=label)
        if ref_line is not None:
            ax.axhline(ref_line, color="black", linestyle="--", linewidth=1.1, label=f"Free-flow ({ref_line:.1f} s)")
        ax.set_xticks(x)
        ax.set_xticklabels([d.upper() for d in DEMANDS])
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(axis="y", alpha=0.25)

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=4, fontsize=8.5, frameon=True, bbox_to_anchor=(0.5, 1.02))
    fig.suptitle("GreenCorridor: DQN v1 vs Multi-Demand DQN v2 (10 seeds per config)", y=1.08, fontsize=12)
    fig.tight_layout()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=180, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {OUT_PATH}")


if __name__ == "__main__":
    main()
