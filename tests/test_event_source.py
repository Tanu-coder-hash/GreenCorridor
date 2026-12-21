from __future__ import annotations

import json
from pathlib import Path

from traffic_ml.demand_replay import generate_route_file
from traffic_ml.event_source import JsonlEventSource, parse_emergency_event
from traffic_ml.runner import run_simulation


def test_parse_and_poll_jsonl(tmp_path: Path) -> None:
    events = [
        {
            "event_id": "m2",
            "vehicle_id": "amb_0",
            "corridor_route": ["J1", "J2", "J3"],
            "target_junction": "J2",
            "eta_s": 18.0,
            "timestamp_s": 50.0,
            "status": "active",
            "confidence": 0.92,
            "source": "vision_mock",
        },
        {
            "event_id": "m1",
            "vehicle_id": "amb_0",
            "corridor_route": ["J1", "J2", "J3"],
            "target_junction": "J1",
            "eta_s": 12.0,
            "timestamp_s": 40.0,
            "status": "ACTIVE",
        },
    ]
    jsonl_path = tmp_path / "events.jsonl"
    jsonl_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    src = JsonlEventSource(jsonl_path)
    assert src.poll(39.0) == []
    first = src.poll(40.0)
    assert len(first) == 1 and first[0].event_id == "m1"
    second = src.poll(55.0)
    assert len(second) == 1 and second[0].event_id == "m2" and second[0].status == "ACTIVE"
    assert parse_emergency_event(events[0]).corridor_route == ("J1", "J2", "J3")
    src.close()


def test_runner_with_jsonl_event_source(tmp_path: Path) -> None:
    rou_path = generate_route_file(tmp_path / "corridor_med.rou.xml", "med", duration_s=300, seed=7)
    mock_events = [
        {"event_id": "e1", "vehicle_id": "amb_0", "target_junction": "J1", "eta_s": 18.0, "timestamp_s": 42.0, "status": "ACTIVE", "source": "vision_mock"},
        {"event_id": "e2", "vehicle_id": "amb_0", "target_junction": "J2", "eta_s": 25.0, "timestamp_s": 55.0, "status": "ACTIVE", "source": "vision_mock"},
        {"event_id": "e3", "vehicle_id": "amb_0", "target_junction": "J1", "eta_s": 0.0, "timestamp_s": 65.0, "status": "CLEAR", "source": "vision_mock"},
        {"event_id": "e4", "vehicle_id": "amb_0", "target_junction": "J3", "eta_s": 20.0, "timestamp_s": 78.0, "status": "ACTIVE", "source": "vision_mock"},
        {"event_id": "e5", "vehicle_id": "amb_0", "target_junction": "J2", "eta_s": 0.0, "timestamp_s": 90.0, "status": "CLEAR", "source": "vision_mock"},
        {"event_id": "e6", "vehicle_id": "amb_0", "target_junction": "J3", "eta_s": 0.0, "timestamp_s": 120.0, "status": "CLEAR", "source": "vision_mock"},
    ]
    jsonl_path = tmp_path / "mock_events.jsonl"
    jsonl_path.write_text("\n".join(json.dumps(e) for e in mock_events) + "\n", encoding="utf-8")

    src = JsonlEventSource(jsonl_path)
    summary = run_simulation(
        rou_file=rou_path,
        net_file="traffic_ml/sumo_net/corridor.net.xml",
        controller_name="queue",
        priority_mode="coordinated",
        duration_s=240,
        amb_depart_s=40.0,
        seed=7,
        gui=False,
        event_source=src,
    )
    assert summary.safety_violations == 0
    assert summary.ambulance_completed is True
