from __future__ import annotations

from dataclasses import dataclass

from contracts.schemas import EmergencyEvent, Phase

EPS = 1e-9


@dataclass(frozen=True)
class SafetyConfig:
    min_green_s: float = 5.0
    yellow_s: float = 3.0
    all_red_s: float = 2.0
    max_red_s: float = 60.0
    max_preempt_s: float = 45.0


def audit_transition(
    prev_phase: Phase,
    next_phase: Phase,
    prev_elapsed_s: float,
    config: SafetyConfig,
) -> str | None:
    if prev_phase == next_phase:
        return None
    if prev_phase == Phase.EW_GREEN:
        if next_phase != Phase.EW_YELLOW:
            return f"illegal transition {prev_phase.value} -> {next_phase.value}"
        if prev_elapsed_s + EPS < config.min_green_s:
            return f"min_green violated: {prev_elapsed_s:.3f} < {config.min_green_s}"
    elif prev_phase == Phase.NS_GREEN:
        if next_phase != Phase.NS_YELLOW:
            return f"illegal transition {prev_phase.value} -> {next_phase.value}"
        if prev_elapsed_s + EPS < config.min_green_s:
            return f"min_green violated: {prev_elapsed_s:.3f} < {config.min_green_s}"
    elif prev_phase in (Phase.EW_YELLOW, Phase.NS_YELLOW):
        if next_phase != Phase.ALL_RED:
            return f"yellow must go to ALL_RED, got {next_phase.value}"
        if prev_elapsed_s + EPS < config.yellow_s:
            return f"yellow violated: {prev_elapsed_s:.3f} < {config.yellow_s}"
    elif prev_phase == Phase.ALL_RED:
        if next_phase not in (Phase.EW_GREEN, Phase.NS_GREEN):
            return f"all-red must go to GREEN, got {next_phase.value}"
        if prev_elapsed_s + EPS < config.all_red_s:
            return f"all_red violated: {prev_elapsed_s:.3f} < {config.all_red_s}"
    return None


class EmergencyEventDeduplicator:
    def __init__(self, ttl_s: float = 20.0) -> None:
        self.ttl_s = ttl_s
        self._seen_event_ids: set[str] = set()
        self._active: dict[tuple[str, str], EmergencyEvent] = {}
        self._latest_ts: dict[tuple[str, str], float] = {}

    def ingest(self, event: EmergencyEvent, sim_time_s: float) -> bool:
        if sim_time_s - event.timestamp_s > self.ttl_s:
            return False
        if event.event_id in self._seen_event_ids:
            return False

        key = (event.vehicle_id, event.target_junction)
        last_ts = self._latest_ts.get(key)
        if last_ts is not None and event.timestamp_s < last_ts:
            return False

        self._seen_event_ids.add(event.event_id)
        self._latest_ts[key] = event.timestamp_s

        if event.status in ("CLEAR", "CANCEL"):
            self._active.pop(key, None)
            return True
        if event.status == "ACTIVE":
            self._active[key] = event
            return True
        return False

    def prune_expired(self, sim_time_s: float) -> None:
        expired = [
            key
            for key, ev in self._active.items()
            if sim_time_s - ev.timestamp_s > self.ttl_s
        ]
        for key in expired:
            self._active.pop(key, None)

    def active_for_junction(
        self, junction_id: str, sim_time_s: float
    ) -> EmergencyEvent | None:
        self.prune_expired(sim_time_s)
        candidates = [
            ev for (_, jid), ev in self._active.items() if jid == junction_id
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda ev: ev.eta_s)

    def all_active(self, sim_time_s: float) -> dict[str, EmergencyEvent]:
        self.prune_expired(sim_time_s)
        result: dict[str, EmergencyEvent] = {}
        for (_, jid), ev in self._active.items():
            prev = result.get(jid)
            if prev is None or ev.eta_s < prev.eta_s:
                result[jid] = ev
        return result


class SafetyMonitor:
    def __init__(
        self,
        junction_id: str,
        config: SafetyConfig | None = None,
        initial_phase: Phase = Phase.EW_GREEN,
    ) -> None:
        if initial_phase not in (Phase.EW_GREEN, Phase.NS_GREEN):
            raise ValueError("initial_phase must be EW_GREEN or NS_GREEN")
        self.junction_id = junction_id
        self.config = config or SafetyConfig()
        self.phase: Phase = initial_phase
        self._pending_green: Phase = initial_phase
        self.time_in_phase_s: float = 0.0
        self.ew_red_s: float = 0.0
        self.ns_red_s: float = 0.0
        self.preempt_elapsed_s: float = 0.0
        self.violations: list[str] = []

    def reset(self, initial_phase: Phase = Phase.EW_GREEN) -> None:
        self.phase = initial_phase
        self._pending_green = initial_phase
        self.time_in_phase_s = 0.0
        self.ew_red_s = 0.0
        self.ns_red_s = 0.0
        self.preempt_elapsed_s = 0.0
        self.violations.clear()

    def step(
        self,
        requested_phase: Phase | None,
        dt: float = 1.0,
        preempt_active: bool = False,
    ) -> Phase:
        if dt <= 0.0:
            raise ValueError("dt must be positive")

        cfg = self.config
        self.time_in_phase_s += dt
        if self.phase == Phase.EW_GREEN:
            self.ns_red_s += dt
            self.ew_red_s = 0.0
        elif self.phase == Phase.NS_GREEN:
            self.ew_red_s += dt
            self.ns_red_s = 0.0
        else:
            self.ew_red_s += dt
            self.ns_red_s += dt

        if preempt_active:
            self.preempt_elapsed_s += dt
        else:
            self.preempt_elapsed_s = 0.0

        prev_phase = self.phase
        prev_elapsed = self.time_in_phase_s

        if self.phase in (Phase.EW_YELLOW, Phase.NS_YELLOW):
            if self.time_in_phase_s + EPS >= cfg.yellow_s:
                self.phase = Phase.ALL_RED
                self.time_in_phase_s = 0.0
        elif self.phase == Phase.ALL_RED:
            if self.time_in_phase_s + EPS >= cfg.all_red_s:
                self.phase = self._pending_green
                self.time_in_phase_s = 0.0
        elif self.phase == Phase.EW_GREEN:
            target = (
                requested_phase
                if requested_phase in (Phase.EW_GREEN, Phase.NS_GREEN)
                else Phase.EW_GREEN
            )
            preempt_hold = preempt_active and self.preempt_elapsed_s < cfg.max_preempt_s
            if self.ns_red_s + EPS >= cfg.max_red_s and not preempt_hold:
                target = Phase.NS_GREEN
            if target == Phase.NS_GREEN and self.time_in_phase_s + EPS >= cfg.min_green_s:
                self._pending_green = Phase.NS_GREEN
                self.phase = Phase.EW_YELLOW
                self.time_in_phase_s = 0.0
        elif self.phase == Phase.NS_GREEN:
            target = (
                requested_phase
                if requested_phase in (Phase.EW_GREEN, Phase.NS_GREEN)
                else Phase.NS_GREEN
            )
            preempt_hold = preempt_active and self.preempt_elapsed_s < cfg.max_preempt_s
            if self.ew_red_s + EPS >= cfg.max_red_s and not preempt_hold:
                target = Phase.EW_GREEN
            if target == Phase.EW_GREEN and self.time_in_phase_s + EPS >= cfg.min_green_s:
                self._pending_green = Phase.EW_GREEN
                self.phase = Phase.NS_YELLOW
                self.time_in_phase_s = 0.0

        error = audit_transition(prev_phase, self.phase, prev_elapsed, cfg)
        if error is not None:
            self.violations.append(error)
        return self.phase
