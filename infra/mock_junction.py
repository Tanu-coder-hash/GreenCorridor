"""Mock junction subscriber validating live MQTT events against Engineer A's safety code."""
from __future__ import annotations

import argparse
import json
import time
import uuid

import paho.mqtt.client as mqtt

from contracts.schemas import JUNCTIONS, Phase
from traffic_ml.event_source import parse_emergency_event
from traffic_ml.safety_monitor import EmergencyEventDeduplicator, SafetyMonitor


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock junction runner consuming MQTT events.")
    parser.add_argument("--broker", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--topic", default="greencorridor/emergency")
    parser.add_argument("--duration-s", type=int, default=15)
    args = parser.parse_args()

    dedup = EmergencyEventDeduplicator(ttl_s=20.0)
    monitors = {jid: SafetyMonitor(jid, initial_phase=Phase.NS_GREEN) for jid in JUNCTIONS}
    received = 0
    accepted = 0

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            client.subscribe(args.topic, qos=1)
            print(f"Mock junctions subscribed to mqtt://{args.broker}:{args.port}/{args.topic}", flush=True)

    def on_message(client, userdata, msg):
        nonlocal received, accepted
        received += 1
        ev = parse_emergency_event(json.loads(msg.payload.decode("utf-8")))
        ok = dedup.ingest(ev, sim_time_s=ev.timestamp_s)
        if ok:
            accepted += 1
        phase = monitors[ev.target_junction].step(
            Phase.EW_GREEN if ev.status == "ACTIVE" else Phase.NS_GREEN,
            dt=1.0,
            preempt_active=(ev.status == "ACTIVE"),
        )
        print(
            f"[RX #{received}] id={ev.event_id} {ev.target_junction} status={ev.status} "
            f"eta={ev.eta_s}s ts={ev.timestamp_s}s dedup_ok={ok} phase={phase.value}",
            flush=True,
        )

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"greencorridor-mock-junc-{uuid.uuid4().hex[:8]}",
    )
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, args.port, keepalive=60)
    client.loop_start()
    try:
        time.sleep(args.duration_s)
    finally:
        client.loop_stop()
        client.disconnect()
        violations = sum(len(m.violations) for m in monitors.values())
        print(f"Summary: received={received}, accepted={accepted}, safety_violations={violations}")


if __name__ == "__main__":
    main()