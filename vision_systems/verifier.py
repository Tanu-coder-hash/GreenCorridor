"""Verify camera candidate tracks against authorized simulated dispatch records."""
from __future__ import annotations

import csv
import json
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CameraCandidate:
    camera_id: str
    approach: str
    detected_ms: int
    confidence: float
    clip_name: str = "unknown"


@dataclass(frozen=True)
class DispatchRecord:
    trip_id: str
    vehicle_id: str
    camera_id: str
    approach: str
    corridor_route: tuple[str, ...]
    window_start_ms: int
    window_end_ms: int
    sim_start_s: float = 42.0


@dataclass(frozen=True)
class VerificationResult:
    accepted: bool
    reason: str
    verification_id: str
    trace_id: str
    camera_id: str
    detected_ms: int
    confidence: float
    trip_id: str | None = None
    vehicle_id: str | None = None
    corridor_route: tuple[str, ...] = ()
    sim_start_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_dispatch_records(path: str | Path) -> list[DispatchRecord]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        DispatchRecord(
            trip_id=str(item["trip_id"]),
            vehicle_id=str(item["vehicle_id"]),
            camera_id=str(item["camera_id"]),
            approach=str(item["approach"]).upper(),
            corridor_route=tuple(str(j) for j in item.get("corridor_route", ["J1", "J2", "J3"])),
            window_start_ms=int(item["window_start_ms"]),
            window_end_ms=int(item["window_end_ms"]),
            sim_start_s=float(item.get("sim_start_s", 42.0)),
        )
        for item in raw
    ]


def load_candidates_from_csv(
    frames_csv: str | Path,
    camera_id: str = "cam_j1_west",
    approach: str = "EW",
    clip_name: str = "edinburgh",
) -> list[CameraCandidate]:
    candidates: list[CameraCandidate] = []
    with Path(frames_csv).open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if int(row["candidate_start"]) == 1:
                candidates.append(
                    CameraCandidate(
                        camera_id=camera_id,
                        approach=approach.upper(),
                        detected_ms=int(row["source_ms"]),
                        confidence=float(row["max_confidence"]),
                        clip_name=clip_name,
                    )
                )
    return candidates


def verify_candidate(
    candidate: CameraCandidate,
    dispatches: list[DispatchRecord],
    min_confidence: float = 0.60,
) -> VerificationResult:
    ver_id = f"ver_{uuid.uuid4().hex[:10]}"
    trace_id = f"trc_{uuid.uuid4().hex[:12]}"

    if candidate.confidence < min_confidence:
        return VerificationResult(
            accepted=False,
            reason=f"low_confidence:{candidate.confidence:.3f}<{min_confidence:.2f}",
            verification_id=ver_id,
            trace_id=trace_id,
            camera_id=candidate.camera_id,
            detected_ms=candidate.detected_ms,
            confidence=candidate.confidence,
        )

    matches = [
        d
        for d in dispatches
        if d.camera_id == candidate.camera_id
        and d.approach == candidate.approach.upper()
        and d.window_start_ms <= candidate.detected_ms <= d.window_end_ms
    ]

    if not matches:
        return VerificationResult(
            accepted=False,
            reason="no_matching_dispatch",
            verification_id=ver_id,
            trace_id=trace_id,
            camera_id=candidate.camera_id,
            detected_ms=candidate.detected_ms,
            confidence=candidate.confidence,
        )

    if len(matches) > 1:
        return VerificationResult(
            accepted=False,
            reason=f"ambiguous_dispatch:{len(matches)}_matches",
            verification_id=ver_id,
            trace_id=trace_id,
            camera_id=candidate.camera_id,
            detected_ms=candidate.detected_ms,
            confidence=candidate.confidence,
        )

    trip = matches[0]
    return VerificationResult(
        accepted=True,
        reason="verified",
        verification_id=ver_id,
        trace_id=trace_id,
        camera_id=candidate.camera_id,
        detected_ms=candidate.detected_ms,
        confidence=candidate.confidence,
        trip_id=trip.trip_id,
        vehicle_id=trip.vehicle_id,
        corridor_route=trip.corridor_route,
        sim_start_s=trip.sim_start_s,
    )