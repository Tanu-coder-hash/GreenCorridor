from __future__ import annotations

from pathlib import Path

from contracts.schemas import EmergencyEvent, JUNCTIONS, JunctionState, Phase


class BaseController:
    def select_phases(
        self, states: dict[str, JunctionState], sim_time_s: float
    ) -> dict[str, Phase]:
        raise NotImplementedError


class FixedTimeController(BaseController):
    def __init__(self, ew_green_s: float = 25.0, ns_green_s: float = 20.0) -> None:
        self.ew_green_s = ew_green_s
        self.ns_green_s = ns_green_s
        self.offsets = {"J1": 0.0, "J2": 10.0, "J3": 20.0}

    def select_phases(
        self, states: dict[str, JunctionState], sim_time_s: float
    ) -> dict[str, Phase]:
        cycle = self.ew_green_s + self.ns_green_s
        out: dict[str, Phase] = {}
        for jid in JUNCTIONS:
            pos = (sim_time_s + self.offsets.get(jid, 0.0)) % cycle
            out[jid] = Phase.EW_GREEN if pos < self.ew_green_s else Phase.NS_GREEN
        return out


class QueueResponsiveController(BaseController):
    def __init__(
        self, queue_diff_threshold: float = 1.0, wait_weight: float = 0.05
    ) -> None:
        self.queue_diff_threshold = queue_diff_threshold
        self.wait_weight = wait_weight

    def select_phases(
        self, states: dict[str, JunctionState], sim_time_s: float
    ) -> dict[str, Phase]:
        out: dict[str, Phase] = {}
        for jid in JUNCTIONS:
            st = states[jid]
            ew_score = st.ew_queue + self.wait_weight * st.ew_wait_s
            ns_score = st.ns_queue + self.wait_weight * st.ns_wait_s
            if st.current_phase == Phase.EW_GREEN:
                out[jid] = (
                    Phase.NS_GREEN
                    if ns_score - ew_score >= self.queue_diff_threshold
                    else Phase.EW_GREEN
                )
            elif st.current_phase == Phase.NS_GREEN:
                out[jid] = (
                    Phase.EW_GREEN
                    if ew_score - ns_score >= self.queue_diff_threshold
                    else Phase.NS_GREEN
                )
            else:
                out[jid] = Phase.EW_GREEN if ew_score >= ns_score else Phase.NS_GREEN
        return out


class DQNController(BaseController):
    def __init__(self, model_path: str | Path) -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(
                f"DQN model not found at {path}. Run train_dqn first."
            )
        from stable_baselines3 import DQN

        self.model = DQN.load(str(path))

    def select_phases(
        self, states: dict[str, JunctionState], sim_time_s: float
    ) -> dict[str, Phase]:
        from traffic_ml.dqn_env import build_global_obs, decode_action

        obs = build_global_obs(states)
        action, _ = self.model.predict(obs, deterministic=True)
        return decode_action(int(action))


class PriorityCoordinator:
    def __init__(
        self,
        mode: str = "coordinated",
        local_eta_s: float = 20.0,
        coord_eta_s: float = 40.0,
    ) -> None:
        if mode not in ("none", "local", "coordinated"):
            raise ValueError(f"Unsupported priority mode: {mode}")
        self.mode = mode
        self.local_eta_s = local_eta_s
        self.coord_eta_s = coord_eta_s

    def apply(
        self,
        phases: dict[str, Phase],
        active_events: dict[str, EmergencyEvent],
    ) -> tuple[dict[str, Phase], dict[str, bool]]:
        adjusted = dict(phases)
        preempt = {jid: False for jid in JUNCTIONS}
        if self.mode == "none":
            return adjusted, preempt

        horizon = self.local_eta_s if self.mode == "local" else self.coord_eta_s
        for jid in JUNCTIONS:
            ev = active_events.get(jid)
            if ev is not None and ev.eta_s <= horizon:
                adjusted[jid] = Phase.EW_GREEN
                preempt[jid] = True
        return adjusted, preempt


def build_controller(name: str, model_path: str | Path = "models/dqn_corridor.zip") -> BaseController:
    if name == "fixed":
        return FixedTimeController()
    if name == "queue":
        return QueueResponsiveController()
    if name == "dqn":
        return DQNController(model_path)
    raise ValueError(f"Unsupported controller: {name}")
