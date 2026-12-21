from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import traci

from contracts.schemas import (
    CORRIDOR_EDGES,
    EW_INCOMING,
    EmergencyEvent,
    JUNCTIONS,
    JunctionState,
    MetricsSummary,
    NS_INCOMING,
    Phase,
)
from traffic_ml.controllers import PriorityCoordinator, build_controller
from traffic_ml.safety_monitor import EmergencyEventDeduplicator, SafetyMonitor

CORRIDOR_LENGTH_M = 1200.0
FREE_FLOW_SPEED_MPS = 13.89
FREE_FLOW_TIME_S = CORRIDOR_LENGTH_M / FREE_FLOW_SPEED_MPS
SEGMENT_LENGTH_M = 300.0


def find_sumo_binary(gui: bool = False) -> str:
    name = "sumo-gui" if gui else "sumo"
    found = shutil.which(name)
    return found if found else name


def build_link_phase_maps() -> dict[str, dict[Phase, str]]:
    maps: dict[str, dict[Phase, str]] = {}
    for jid in JUNCTIONS:
        links = traci.trafficlight.getControlledLinks(jid)
        ew_flags: list[bool] = []
        for link in links:
            in_lane = link[0][0]
            in_edge = in_lane.rsplit("_", 1)[0]
            ew_flags.append(in_edge in EW_INCOMING[jid])
        maps[jid] = {
            Phase.EW_GREEN: "".join("G" if is_ew else "r" for is_ew in ew_flags),
            Phase.EW_YELLOW: "".join("y" if is_ew else "r" for is_ew in ew_flags),
            Phase.ALL_RED: "r" * len(ew_flags),
            Phase.NS_GREEN: "".join("r" if is_ew else "G" for is_ew in ew_flags),
            Phase.NS_YELLOW: "".join("r" if is_ew else "y" for is_ew in ew_flags),
        }
    return maps


def ensure_ambulance_spawned(
    amb_id: str, sim_time_s: float, amb_depart_s: float, already_added: bool
) -> bool:
    if already_added or sim_time_s < amb_depart_s:
        return already_added
    if "amb_route" not in traci.route.getIDList():
        traci.route.add("amb_route", list(CORRIDOR_EDGES))
    if "ambulance" not in traci.vehicletype.getIDList():
        traci.vehicletype.copy("DEFAULT_VEHTYPE", "ambulance")
        traci.vehicletype.setVehicleClass("ambulance", "emergency")
        traci.vehicletype.setColor("ambulance", (255, 0, 0, 255))
        traci.vehicletype.setMaxSpeed("ambulance", FREE_FLOW_SPEED_MPS)
        traci.vehicletype.setSpeedFactor("ambulance", 1.0)
        traci.vehicletype.setLength("ambulance", 6.0)
        traci.vehicletype.setShapeClass("ambulance", "emergency")
    traci.vehicle.add(
        vehID=amb_id,
        routeID="amb_route",
        typeID="ambulance",
        depart="now",
        departLane="best",
        departSpeed="max",
    )
    return True


def extract_ambulance_events(
    amb_id: str, sim_time_s: float, seq_counter: list[int]
) -> list[EmergencyEvent]:
    if amb_id not in traci.vehicle.getIDList():
        return []
    road = traci.vehicle.getRoadID(amb_id)
    if road.startswith(":"):
        return []

    lane_pos = traci.vehicle.getLanePosition(amb_id)
    try:
        edge_len = traci.lane.getLength(f"{road}_0")
    except Exception:
        edge_len = SEGMENT_LENGTH_M
    rem = max(0.0, edge_len - lane_pos)
    speed_est = max(traci.vehicle.getSpeed(amb_id), 8.0)

    def mk_event(jid: str, status: str, eta_s: float) -> EmergencyEvent:
        seq_counter[0] += 1
        return EmergencyEvent(
            event_id=f"ev_{seq_counter[0]}",
            vehicle_id=amb_id,
            corridor_route=JUNCTIONS,
            target_junction=jid,
            eta_s=eta_s,
            timestamp_s=sim_time_s,
            status=status,
        )

    events: list[EmergencyEvent] = []
    if road == "W0_J1":
        events.append(mk_event("J1", "ACTIVE", rem / speed_est))
        events.append(mk_event("J2", "ACTIVE", (rem + SEGMENT_LENGTH_M) / speed_est))
        events.append(mk_event("J3", "ACTIVE", (rem + 2 * SEGMENT_LENGTH_M) / speed_est))
    elif road == "J1_J2":
        events.append(mk_event("J1", "CLEAR", 0.0))
        events.append(mk_event("J2", "ACTIVE", rem / speed_est))
        events.append(mk_event("J3", "ACTIVE", (rem + SEGMENT_LENGTH_M) / speed_est))
    elif road == "J2_J3":
        events.append(mk_event("J1", "CLEAR", 0.0))
        events.append(mk_event("J2", "CLEAR", 0.0))
        events.append(mk_event("J3", "ACTIVE", rem / speed_est))
    elif road == "J3_E0":
        for jid in JUNCTIONS:
            events.append(mk_event(jid, "CLEAR", 0.0))
    return events


def collect_junction_states(
    monitors: dict[str, SafetyMonitor],
    active_events: dict[str, EmergencyEvent],
) -> dict[str, JunctionState]:
    states: dict[str, JunctionState] = {}
    for jid in JUNCTIONS:
        ew_q = sum(traci.edge.getLastStepHaltingNumber(e) for e in EW_INCOMING[jid])
        ns_q = sum(traci.edge.getLastStepHaltingNumber(e) for e in NS_INCOMING[jid])
        ew_w = sum(traci.edge.getWaitingTime(e) for e in EW_INCOMING[jid])
        ns_w = sum(traci.edge.getWaitingTime(e) for e in NS_INCOMING[jid])
        ev = active_events.get(jid)
        eta = ev.eta_s if ev is not None else None
        states[jid] = JunctionState(
            junction_id=jid,
            current_phase=monitors[jid].phase,
            time_in_phase_s=monitors[jid].time_in_phase_s,
            ew_queue=int(ew_q),
            ns_queue=int(ns_q),
            ew_wait_s=float(ew_w),
            ns_wait_s=float(ns_w),
            ambulance_present=(eta is not None and eta <= 25.0),
            ambulance_eta_s=eta,
        )
    return states


def run_simulation(
    rou_file: str | Path,
    net_file: str | Path = "traffic_ml/sumo_net/corridor.net.xml",
    controller_name: str = "queue",
    priority_mode: str = "coordinated",
    model_path: str | Path = "models/dqn_corridor.zip",
    duration_s: int = 240,
    amb_depart_s: float = 40.0,
    seed: int = 7,
    gui: bool = False,
    demand_level: str = "med",
    event_source: object | None = None,
) -> MetricsSummary:
    net_path = str(Path(net_file).resolve())
    rou_path = str(Path(rou_file).resolve())
    if not Path(net_path).exists():
        raise FileNotFoundError(f"Network file not found: {net_path}")
    if not Path(rou_path).exists():
        raise FileNotFoundError(f"Route file not found: {rou_path}")

    controller = build_controller(controller_name, model_path=model_path)
    coordinator = PriorityCoordinator(mode=priority_mode)
    monitors = {jid: SafetyMonitor(jid) for jid in JUNCTIONS}
    dedup = EmergencyEventDeduplicator(ttl_s=20.0)

    sumo_cmd = [
        find_sumo_binary(gui=gui),
        "-n",
        net_path,
        "-r",
        rou_path,
        "--no-warnings",
        "true",
        "--no-step-log",
        "true",
        "--time-to-teleport",
        "-1",
        "--seed",
        str(seed),
    ]
    if gui:
        sumo_cmd.extend(["--delay", "80"])
    else:
        sumo_cmd.extend(["--quit-on-end", "true"])

    amb_id = "amb_0"
    amb_added = False
    amb_actual_depart_s: float | None = None
    amb_arrival_s: float | None = None
    amb_stops = 0
    amb_was_moving = True
    cur_amb_wait = 0.0
    amb_max_wait_s = 0.0
    seq_counter = [0]

    depart_times: dict[str, float] = {}
    live_waits: dict[str, float] = {}
    arrived_waits: list[float] = []
    arrived_travel_times: list[float] = []

    traci.start(sumo_cmd)
    try:
        phase_maps = build_link_phase_maps()
        for jid in JUNCTIONS:
            traci.trafficlight.setRedYellowGreenState(
                jid, phase_maps[jid][monitors[jid].phase]
            )

        for step_idx in range(duration_s):
            sim_time_s = float(step_idx)
            amb_added = ensure_ambulance_spawned(
                amb_id, sim_time_s, amb_depart_s, amb_added
            )

            incoming = (
                event_source.poll(sim_time_s)
                if event_source is not None
                else extract_ambulance_events(amb_id, sim_time_s, seq_counter)
            )
            for ev in incoming:
                dedup.ingest(ev, sim_time_s)
            active_events = dedup.all_active(sim_time_s)

            states = collect_junction_states(monitors, active_events)
            requested = controller.select_phases(states, sim_time_s)
            adjusted, preempt_flags = coordinator.apply(requested, active_events)

            for jid in JUNCTIONS:
                new_phase = monitors[jid].step(
                    adjusted[jid], dt=1.0, preempt_active=preempt_flags[jid]
                )
                traci.trafficlight.setRedYellowGreenState(
                    jid, phase_maps[jid][new_phase]
                )

            traci.simulationStep()
            post_time_s = sim_time_s + 1.0

            for vid in traci.simulation.getDepartedIDList():
                if vid == amb_id:
                    amb_actual_depart_s = post_time_s
                else:
                    depart_times[vid] = post_time_s

            active_ids = set(traci.vehicle.getIDList())
            for vid in active_ids:
                if vid != amb_id:
                    live_waits[vid] = traci.vehicle.getAccumulatedWaitingTime(vid)

            if amb_id in active_ids:
                spd = traci.vehicle.getSpeed(amb_id)
                if spd < 0.1:
                    cur_amb_wait += 1.0
                    amb_max_wait_s = max(amb_max_wait_s, cur_amb_wait)
                    if amb_was_moving:
                        amb_stops += 1
                    amb_was_moving = False
                else:
                    cur_amb_wait = 0.0
                    if spd >= 0.5:
                        amb_was_moving = True

            for vid in traci.simulation.getArrivedIDList():
                if vid == amb_id:
                    amb_arrival_s = post_time_s
                    for jid in JUNCTIONS:
                        seq_counter[0] += 1
                        dedup.ingest(
                            EmergencyEvent(
                                event_id=f"ev_{seq_counter[0]}",
                                vehicle_id=amb_id,
                                corridor_route=JUNCTIONS,
                                target_junction=jid,
                                eta_s=0.0,
                                timestamp_s=post_time_s,
                                status="CLEAR",
                            ),
                            post_time_s,
                        )
                else:
                    d_t = depart_times.pop(vid, None)
                    if d_t is not None:
                        arrived_travel_times.append(post_time_s - d_t)
                    arrived_waits.append(live_waits.pop(vid, 0.0))
    finally:
        if event_source is not None:
            event_source.close()
        try:
            traci.close(False)
        except Exception:
            pass

    amb_completed = amb_actual_depart_s is not None and amb_arrival_s is not None
    amb_travel_s = (
        round(amb_arrival_s - amb_actual_depart_s, 3) if amb_completed else None
    )
    amb_delay_s = (
        round(max(0.0, amb_travel_s - FREE_FLOW_TIME_S), 3)
        if amb_travel_s is not None
        else None
    )
    all_waits = arrived_waits if arrived_waits else list(live_waits.values())
    avg_wait_s = round(sum(all_waits) / len(all_waits), 3) if all_waits else 0.0
    avg_tt_s = (
        round(sum(arrived_travel_times) / len(arrived_travel_times), 3)
        if arrived_travel_times
        else None
    )
    total_violations = sum(len(m.violations) for m in monitors.values())

    return MetricsSummary(
        controller=controller_name,
        priority_mode=priority_mode,
        demand_level=demand_level,
        seed=seed,
        duration_s=duration_s,
        ambulance_completed=amb_completed,
        ambulance_travel_time_s=amb_travel_s,
        ambulance_delay_s=amb_delay_s,
        ambulance_stops=amb_stops,
        ambulance_max_wait_s=round(amb_max_wait_s, 3),
        avg_vehicle_wait_s=avg_wait_s,
        avg_vehicle_travel_time_s=avg_tt_s,
        throughput_vehicles=len(arrived_travel_times),
        safety_violations=total_violations,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Single-writer TraCI corridor runner.")
    parser.add_argument("--rou", default="data/corridor_med.rou.xml")
    parser.add_argument("--net", default="traffic_ml/sumo_net/corridor.net.xml")
    parser.add_argument("--controller", choices=["fixed", "queue", "dqn"], default="queue")
    parser.add_argument(
        "--priority", choices=["none", "local", "coordinated"], default="coordinated"
    )
    parser.add_argument("--model", default="models/dqn_corridor.zip")
    parser.add_argument("--duration-s", type=int, default=240)
    parser.add_argument("--amb-depart-s", type=float, default=40.0)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--event-jsonl", default=None)
    parser.add_argument("--mqtt-broker", default=None)
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-topic", default="greencorridor/emergency")
    args = parser.parse_args()

    event_source = None
    if args.event_jsonl:
        from traffic_ml.event_source import JsonlEventSource
        event_source = JsonlEventSource(args.event_jsonl)
    elif args.mqtt_broker:
        from traffic_ml.event_source import MqttEventSource
        event_source = MqttEventSource(
            broker=args.mqtt_broker,
            port=args.mqtt_port,
            topic=args.mqtt_topic,
        )

    summary = run_simulation(
        rou_file=args.rou,
        net_file=args.net,
        controller_name=args.controller,
        priority_mode=args.priority,
        model_path=args.model,
        duration_s=args.duration_s,
        amb_depart_s=args.amb_depart_s,
        seed=args.seed,
        gui=args.gui,
        event_source=event_source,
    )
    print(json.dumps(summary.to_dict(), indent=2))
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary.to_dict(), indent=2) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
