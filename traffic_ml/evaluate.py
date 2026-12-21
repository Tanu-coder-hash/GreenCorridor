from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from traffic_ml.runner import run_simulation


def _stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "std": None, "min": None, "max": None}
    return {
        "mean": round(statistics.mean(values), 3),
        "std": round(statistics.pstdev(values), 3),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch evaluation harness for GreenCorridor.")
    parser.add_argument("--demands", default="low,med,high")
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--duration-s", type=int, default=1500)
    parser.add_argument("--amb-depart-s", type=float, default=300.0)
    parser.add_argument("--controllers", default="fixed,queue,dqn")
    parser.add_argument("--priorities", default="none,coordinated")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--net", default="traffic_ml/sumo_net/corridor.net.xml")
    parser.add_argument("--model", default="models/dqn_corridor.zip")
    parser.add_argument("--out", default="docs/experiment_report.json")
    args = parser.parse_args()

    demands = [d.strip() for d in args.demands.split(",") if d.strip()]
    controllers = [c.strip() for c in args.controllers.split(",") if c.strip()]
    priorities = [p.strip() for p in args.priorities.split(",") if p.strip()]

    if "dqn" in controllers and not Path(args.model).exists():
        raise FileNotFoundError(
            f"Missing DQN model {args.model}. Run train_dqn first or pass --controllers fixed,queue."
        )

    runs: list[dict] = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    total = len(demands) * args.seeds * len(controllers) * len(priorities)
    done = 0

    for demand in demands:
        rou_path = Path(args.data_dir) / f"corridor_{demand}.rou.xml"
        if not rou_path.exists():
            raise FileNotFoundError(f"Missing route file {rou_path}. Run demand_replay first.")
        for controller in controllers:
            for priority in priorities:
                key = f"{demand}|{controller}|{priority}"
                for seed in range(1, args.seeds + 1):
                    summary = run_simulation(
                        rou_file=rou_path,
                        net_file=args.net,
                        controller_name=controller,
                        priority_mode=priority,
                        model_path=args.model,
                        duration_s=args.duration_s,
                        amb_depart_s=args.amb_depart_s,
                        seed=seed,
                        gui=False,
                        demand_level=demand,
                    )
                    rec = summary.to_dict()
                    runs.append(rec)
                    grouped[key].append(rec)
                    done += 1
                    if done % 10 == 0 or done == total:
                        print(f"[{done}/{total}] {key} seed={seed} amb_tt={rec['ambulance_travel_time_s']} viol={rec['safety_violations']}")

    aggregates: dict[str, dict] = {}
    for key, items in sorted(grouped.items()):
        amb_tt = [r["ambulance_travel_time_s"] for r in items if r["ambulance_travel_time_s"] is not None]
        amb_delay = [r["ambulance_delay_s"] for r in items if r["ambulance_delay_s"] is not None]
        veh_wait = [r["avg_vehicle_wait_s"] for r in items]
        throughput = [float(r["throughput_vehicles"]) for r in items]
        aggregates[key] = {
            "runs": len(items),
            "amb_completed": sum(1 for r in items if r["ambulance_completed"]),
            "amb_travel_time_s": _stats(amb_tt),
            "amb_delay_s": _stats(amb_delay),
            "avg_vehicle_wait_s": _stats(veh_wait),
            "throughput_vehicles": _stats(throughput),
            "total_safety_violations": sum(r["safety_violations"] for r in items),
        }

    report = {
        "meta": {
            "demands": demands,
            "seeds": args.seeds,
            "duration_s": args.duration_s,
            "amb_depart_s": args.amb_depart_s,
            "controllers": controllers,
            "priorities": priorities,
            "total_runs": total,
        },
        "aggregates": aggregates,
        "runs": runs,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="ascii")
    print(f"Saved report: {out_path}")
    for key, agg in aggregates.items():
        print(
            f"  {key:30s} amb_tt_mean={agg['amb_travel_time_s']['mean']} "
            f"veh_wait_mean={agg['avg_vehicle_wait_s']['mean']} viol={agg['total_safety_violations']}"
        )


if __name__ == "__main__":
    main()
