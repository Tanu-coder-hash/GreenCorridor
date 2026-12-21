from __future__ import annotations

from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
import traci
from gymnasium import spaces

from contracts.schemas import JUNCTIONS, JunctionState, Phase
from traffic_ml.runner import (
    build_link_phase_maps,
    collect_junction_states,
    ensure_ambulance_spawned,
    extract_ambulance_events,
    find_sumo_binary,
)
from traffic_ml.safety_monitor import EmergencyEventDeduplicator, SafetyMonitor

OBS_DIM = len(JUNCTIONS) * 9
N_ACTIONS = 8


def build_global_obs(states: dict[str, JunctionState]) -> np.ndarray:
    feats: list[float] = []
    for jid in JUNCTIONS:
        st = states[jid]
        feats.extend(
            [
                1.0 if st.current_phase == Phase.EW_GREEN else 0.0,
                1.0 if st.current_phase == Phase.NS_GREEN else 0.0,
                min(st.time_in_phase_s / 60.0, 1.0),
                min(st.ew_queue / 20.0, 1.0),
                min(st.ns_queue / 20.0, 1.0),
                min(st.ew_wait_s / 300.0, 1.0),
                min(st.ns_wait_s / 300.0, 1.0),
                1.0 if st.ambulance_present else 0.0,
                1.0 if st.ambulance_eta_s is None else min(st.ambulance_eta_s / 60.0, 1.0),
            ]
        )
    return np.clip(np.asarray(feats, dtype=np.float32), 0.0, 1.0)


def decode_action(action: int) -> dict[str, Phase]:
    a = int(action)
    return {
        "J1": Phase.NS_GREEN if (a & 1) else Phase.EW_GREEN,
        "J2": Phase.NS_GREEN if (a & 2) else Phase.EW_GREEN,
        "J3": Phase.NS_GREEN if (a & 4) else Phase.EW_GREEN,
    }


class CorridorDQNEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(
        self,
        rou_file: str | Path = "data/corridor_med.rou.xml",
        net_file: str | Path = "traffic_ml/sumo_net/corridor.net.xml",
        episode_duration_s: int = 300,
        decision_dt_s: int = 2,
        amb_depart_s: float = 60.0,
        seed: int = 7,
    ) -> None:
        super().__init__()
        self.rou_file = str(Path(rou_file).resolve())
        self.net_file = str(Path(net_file).resolve())
        self.episode_duration_s = episode_duration_s
        self.decision_dt_s = decision_dt_s
        self.amb_depart_s = amb_depart_s
        self.base_seed = seed
        self._episode_idx = 0

        self.action_space = spaces.Discrete(N_ACTIONS)
        self.observation_space = spaces.Box(
            low=0.0, high=1.0, shape=(OBS_DIM,), dtype=np.float32
        )

        self.monitors = {jid: SafetyMonitor(jid) for jid in JUNCTIONS}
        self.dedup = EmergencyEventDeduplicator(ttl_s=20.0)
        self.phase_maps: dict[str, dict[Phase, str]] = {}
        self._started = False
        self._sim_time_s = 0.0
        self._amb_added = False
        self._seq_counter = [0]

    def _sumo_args(self, seed: int) -> list[str]:
        return [
            "-n",
            self.net_file,
            "-r",
            self.rou_file,
            "--no-warnings",
            "true",
            "--no-step-log",
            "true",
            "--time-to-teleport",
            "-1",
            "--seed",
            str(seed),
        ]

    def _start_or_reload(self, seed: int) -> None:
        args = self._sumo_args(seed)
        if self._started:
            try:
                traci.load(args)
                return
            except Exception:
                self.close()
        traci.start([find_sumo_binary(gui=False), *args])
        self._started = True

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)
        run_seed = seed if seed is not None else self.base_seed + self._episode_idx
        self._episode_idx += 1

        self._start_or_reload(run_seed)
        for m in self.monitors.values():
            m.reset(Phase.EW_GREEN)
        self.dedup = EmergencyEventDeduplicator(ttl_s=20.0)
        self._sim_time_s = 0.0
        self._amb_added = False
        self._seq_counter = [0]
        self.phase_maps = build_link_phase_maps()
        for jid in JUNCTIONS:
            traci.trafficlight.setRedYellowGreenState(
                jid, self.phase_maps[jid][self.monitors[jid].phase]
            )

        states = collect_junction_states(self.monitors, {})
        return build_global_obs(states), {}

    def step(
        self, action: int
    ) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        requested = decode_action(int(action))
        amb_id = "amb_0"
        states: dict[str, JunctionState] = {}
        total_reward = 0.0

        for _ in range(self.decision_dt_s):
            self._amb_added = ensure_ambulance_spawned(
                amb_id, self._sim_time_s, self.amb_depart_s, self._amb_added
            )
            for ev in extract_ambulance_events(amb_id, self._sim_time_s, self._seq_counter):
                self.dedup.ingest(ev, self._sim_time_s)
            active = self.dedup.all_active(self._sim_time_s)

            for jid in JUNCTIONS:
                new_phase = self.monitors[jid].step(requested[jid], dt=1.0)
                traci.trafficlight.setRedYellowGreenState(
                    jid, self.phase_maps[jid][new_phase]
                )

            traci.simulationStep()
            self._sim_time_s += 1.0

            active = self.dedup.all_active(self._sim_time_s)
            states = collect_junction_states(self.monitors, active)
            total_q = sum(s.ew_queue + s.ns_queue for s in states.values())
            total_w = sum(s.ew_wait_s + s.ns_wait_s for s in states.values())
            amb_pen = (
                1.0
                if (
                    amb_id in traci.vehicle.getIDList()
                    and traci.vehicle.getSpeed(amb_id) < 1.0
                )
                else 0.0
            )
            total_reward -= total_q / 20.0 + total_w / 500.0 + 0.5 * amb_pen

        obs = build_global_obs(states)
        terminated = False
        truncated = self._sim_time_s >= self.episode_duration_s
        violations = sum(len(m.violations) for m in self.monitors.values())
        return obs, float(total_reward), terminated, truncated, {"safety_violations": violations}

    def close(self) -> None:
        if self._started:
            try:
                traci.close(False)
            except Exception:
                pass
            self._started = False
