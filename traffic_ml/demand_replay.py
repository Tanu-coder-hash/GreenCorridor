from __future__ import annotations

import argparse
import random
from pathlib import Path

DEMAND_RATES = {
    "low": {
        "ew_through": 0.045,
        "we_through": 0.035,
        "ns_1": 0.015,
        "sn_1": 0.015,
        "ns_2": 0.015,
        "sn_2": 0.015,
        "ns_3": 0.015,
        "sn_3": 0.015,
    },
    "med": {
        "ew_through": 0.085,
        "we_through": 0.065,
        "ns_1": 0.030,
        "sn_1": 0.030,
        "ns_2": 0.030,
        "sn_2": 0.030,
        "ns_3": 0.030,
        "sn_3": 0.030,
    },
    "high": {
        "ew_through": 0.130,
        "we_through": 0.100,
        "ns_1": 0.045,
        "sn_1": 0.045,
        "ns_2": 0.045,
        "sn_2": 0.045,
        "ns_3": 0.045,
        "sn_3": 0.045,
    },
}

ROUTES = {
    "amb_route": "W0_J1 J1_J2 J2_J3 J3_E0",
    "ew_through": "W0_J1 J1_J2 J2_J3 J3_E0",
    "we_through": "E0_J3 J3_J2 J2_J1 J1_W0",
    "ns_1": "N1_J1 J1_S1",
    "sn_1": "S1_J1 J1_N1",
    "ns_2": "N2_J2 J2_S2",
    "sn_2": "S2_J2 J2_N2",
    "ns_3": "N3_J3 J3_S3",
    "sn_3": "S3_J3 J3_N3",
}


def generate_route_file(
    out_path: str | Path,
    level: str,
    duration_s: int = 1800,
    seed: int = 42,
) -> Path:
    if level not in DEMAND_RATES:
        raise ValueError(f"Unknown demand level: {level}")
    rng = random.Random(seed)
    vehicles: list[tuple[float, str, str]] = []
    idx = 0
    for route_id, rate in DEMAND_RATES[level].items():
        t = rng.expovariate(rate)
        while t < duration_s:
            idx += 1
            vehicles.append((round(t, 2), f"veh_{idx:05d}", route_id))
            t += max(1.0, rng.expovariate(rate))
    vehicles.sort(key=lambda item: (item[0], item[1]))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<routes>",
        '    <vType id="car" accel="2.6" decel="4.5" length="4.5" maxSpeed="13.89" color="0.85,0.85,0.9"/>',
        '    <vType id="ambulance" vClass="emergency" accel="3.0" decel="4.5" length="6.0" maxSpeed="13.89" speedFactor="1.0" color="1,0,0" guiShape="emergency"/>',
    ]
    for route_id, edges in ROUTES.items():
        lines.append(f'    <route id="{route_id}" edges="{edges}"/>')
    for depart, vid, route_id in vehicles:
        lines.append(
            f'    <vehicle id="{vid}" type="car" route="{route_id}" depart="{depart:.2f}" departLane="best" departSpeed="max"/>'
        )
    lines.append("</routes>")

    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def generate_all_synthetic(
    out_dir: str | Path, duration_s: int = 1800, seed: int = 42
) -> list[Path]:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for offset, level in enumerate(("low", "med", "high")):
        paths.append(
            generate_route_file(
                target / f"corridor_{level}.rou.xml",
                level=level,
                duration_s=duration_s,
                seed=seed + offset * 100,
            )
        )
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic SUMO route files.")
    parser.add_argument("--mode", choices=["synthetic"], default="synthetic")
    parser.add_argument("--out-dir", default="data")
    parser.add_argument("--duration-s", type=int, default=1800)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    created = generate_all_synthetic(
        out_dir=args.out_dir, duration_s=args.duration_s, seed=args.seed
    )
    for path in created:
        print(f"Generated {path}")


if __name__ == "__main__":
    main()
