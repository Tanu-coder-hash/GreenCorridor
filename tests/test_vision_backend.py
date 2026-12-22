from __future__ import annotations

import json
from pathlib import Path

from traffic_ml.event_source import JsonlEventSource
from traffic_ml.safety_monitor import EmergencyEventDeduplicator
from vision_systems.coordinator import plan_corridor_events, write_jsonl
from vision_systems.verifier import (
    CameraCandidate,
    load_candidates_from_csv,
    load_dispatch_records,
    verify_candidate,
)


def test_edinburgh_csv_verifies_and_plans_corridor(tmp_path: Path) -> None:
    dispatches = load_dispatch_records("vision_systems/sample_dispatch.json")
    candidates = load_candidates_from_csv(
        "vision_systems/evidence/edinburgh-cuda-full/frames.csv",
        camera_id="cam_j1_west",
        approach="EW",
    )
    assert len(candidates) == 1
    ver = verify_candidate(candidates[0], dispatches)
    assert ver.accepted is True
    assert ver.vehicle_id == "amb_0"

    events = plan_corridor_events(ver)
    assert len(events) == 9
    assert [e.target_junction for e in events[:3]] == ["J1", "J2", "J3"]
    assert sum(1 for e in events if e.status == "CLEAR") == 3

    out = write_jsonl(events, tmp_path / "events.jsonl")
    src = JsonlEventSource(out)
    dedup = EmergencyEventDeduplicator(ttl_s=20.0)
    polled = src.poll(1000.0)
    assert len(polled) == 9
    # Duplicate delivery must be rejected by Engineer A's deduplicator
    assert dedup.ingest(polled[0], polled[0].timestamp_s) is True
    assert dedup.ingest(polled[0], polled[0].timestamp_s) is False


def test_poznan_miss_emits_zero_candidates() -> None:
    candidates = load_candidates_from_csv(
        "vision_systems/evidence/poznan-cuda-full/frames.csv",
        camera_id="cam_j1_west",
        approach="EW",
    )
    assert candidates == []


def test_rejects_low_confidence_and_unmatched_dispatch() -> None:
    dispatches = load_dispatch_records("vision_systems/sample_dispatch.json")

    low = CameraCandidate("cam_j1_west", "EW", detected_ms=9405, confidence=0.45)
    assert verify_candidate(low, dispatches).accepted is False

    stale = CameraCandidate("cam_j1_west", "EW", detected_ms=25000, confidence=0.80)
    assert verify_candidate(stale, dispatches).reason == "no_matching_dispatch"

    wrong_dir = CameraCandidate("cam_j1_west", "NS", detected_ms=9405, confidence=0.80)
    assert verify_candidate(wrong_dir, dispatches).reason == "no_matching_dispatch"