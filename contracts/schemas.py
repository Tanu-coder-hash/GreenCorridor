from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

JUNCTIONS = ("J1", "J2", "J3")
CORRIDOR_EDGES = ("W0_J1", "J1_J2", "J2_J3", "J3_E0")

EW_INCOMING = {
    "J1": frozenset({"W0_J1", "J2_J1"}),
    "J2": frozenset({"J1_J2", "J3_J2"}),
    "J3": frozenset({"J2_J3", "E0_J3"}),
}

NS_INCOMING = {
    "J1": frozenset({"N1_J1", "S1_J1"}),
    "J2": frozenset({"N2_J2", "S2_J2"}),
    "J3": frozenset({"N3_J3", "S3_J3"}),
}


class Phase(str, Enum):
    EW_GREEN = "EW_GREEN"
    EW_YELLOW = "EW_YELLOW"
    ALL_RED = "ALL_RED"
    NS_GREEN = "NS_GREEN"
    NS_YELLOW = "NS_YELLOW"


class ControllerType(str, Enum):
    FIXED = "fixed"
    QUEUE = "queue"
    DQN = "dqn"


class PriorityMode(str, Enum):
    NONE = "none"
    LOCAL = "local"
    COORDINATED = "coordinated"


@dataclass(frozen=True)
class EmergencyEvent:
    event_id: str
    vehicle_id: str
    corridor_route: tuple[str, ...]
    target_junction: str
    eta_s: float
    timestamp_s: float
    status: str  # "ACTIVE", "CLEAR", or "CANCEL"
    confidence: float = 1.0
    source: str = "sumo_ground_truth"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SignalCommand:
    junction_id: str
    requested_phase: Phase
    timestamp_s: float
    reason: str
    priority: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["requested_phase"] = self.requested_phase.value
        return data


@dataclass(frozen=True)
class JunctionState:
    junction_id: str
    current_phase: Phase
    time_in_phase_s: float
    ew_queue: int
    ns_queue: int
    ew_wait_s: float
    ns_wait_s: float
    ambulance_present: bool
    ambulance_eta_s: float | None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["current_phase"] = self.current_phase.value
        return data


@dataclass(frozen=True)
class MetricsSummary:
    controller: str
    priority_mode: str
    demand_level: str
    seed: int
    duration_s: int
    ambulance_completed: bool
    ambulance_travel_time_s: float | None
    ambulance_delay_s: float | None
    ambulance_stops: int
    ambulance_max_wait_s: float
    avg_vehicle_wait_s: float
    avg_vehicle_travel_time_s: float | None
    throughput_vehicles: int
    safety_violations: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
