from __future__ import annotations

from pathlib import Path

from traffic_ml.demand_replay import generate_route_file
from traffic_ml.runner import run_simulation


def test_corridor_end_to_end_smoke(tmp_path: Path) -> None:
    rou_path = generate_route_file(tmp_path / "corridor_med.rou.xml", "med", duration_s=300, seed=7)
    summary = run_simulation(
        rou_file=rou_path,
        net_file="traffic_ml/sumo_net/corridor.net.xml",
        controller_name="queue",
        priority_mode="coordinated",
        duration_s=240,
        amb_depart_s=40.0,
        seed=7,
        gui=False,
    )
    assert summary.safety_violations == 0
    assert summary.ambulance_completed is True
    assert summary.ambulance_travel_time_s is not None and summary.ambulance_travel_time_s > 0
    assert summary.throughput_vehicles > 0
