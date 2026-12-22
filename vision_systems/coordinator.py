"""Build, journal, sign, and publish EmergencyEvent streams (JSONL and/or MQTT)."""
from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path
from typing import Iterable

from contracts.schemas import EmergencyEvent, JUNCTIONS
from vision_systems.verifier import (
    VerificationResult,
    load_candidates_from_csv,
    load_dispatch_records,
    verify_candidate,
)

SEGMENT_LENGTH_M = 300.0
DEFAULT_SPEED_MPS = 12.0  # Conservative corridor estimate vs 13.89 m/s free-flow


def plan_corridor_events(
    verification: VerificationResult,
    speed_mps: float = DEFAULT_SPEED_MPS,
    initial_dist_m: float = 240.0,
    source: str = "vision_coordinator",
) -> list[EmergencyEvent]:
    """Generate J1->J2->J3 ACTIVE and CLEAR EmergencyEvent sequence."""
    if not verification.accepted or verification.vehicle_id is None or verification.sim_start_s is None:
        return []

    route = verification.corridor_route or JUNCTIONS
    t0 = verification.sim_start_s
    seq = 0

    def mk(jid: str, status: str, eta_s: float, ts_s: float) -> EmergencyEvent:
        nonlocal seq
        seq += 1
        return EmergencyEvent(
            event_id=f"{verification.verification_id}_{seq:03d}",
            vehicle_id=verification.vehicle_id,
            corridor_route=route,
            target_junction=jid,
            eta_s=round(max(0.0, eta_s), 2),
            timestamp_s=round(ts_s, 2),
            status=status,
            confidence=round(verification.confidence, 4),
            source=source,
        )

    events: list[EmergencyEvent] = []
    t_j1 = initial_dist_m / speed_mps
    t_seg = SEGMENT_LENGTH_M / speed_mps

    for idx, jid in enumerate(route):
        events.append(mk(jid, "ACTIVE", t_j1 + idx * t_seg, t0))

    elapsed = t_j1 + 2.0
    for passed_idx in range(len(route)):
        now_s = t0 + elapsed
        passed_jid = route[passed_idx]
        events.append(mk(passed_jid, "CLEAR", 0.0, now_s))
        for next_idx in range(passed_idx + 1, len(route)):
            rem_s = max(1.0, (next_idx - passed_idx) * t_seg - 2.0)
            events.append(mk(route[next_idx], "ACTIVE", rem_s, now_s))
        elapsed += t_seg

    return sorted(events, key=lambda e: (e.timestamp_s, e.event_id))


def write_jsonl(events: Iterable[EmergencyEvent], out_path: str | Path) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(ev.to_dict()) for ev in events]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def publish_mqtt(
    events: list[EmergencyEvent],
    broker: str = "localhost",
    port: int = 1883,
    topic: str = "greencorridor/emergency",
    realtime_scale: float = 0.0,
    signatures: dict[str, str] | None = None,
) -> int:
    import paho.mqtt.client as mqtt

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"greencorridor-coord-{uuid.uuid4().hex[:8]}",
    )
    client.connect(broker, port, keepalive=60)
    client.loop_start()
    published = 0
    try:
        prev_ts: float | None = None
        for ev in events:
            if realtime_scale > 0.0 and prev_ts is not None:
                delta = max(0.0, ev.timestamp_s - prev_ts) * realtime_scale
                if delta > 0:
                    time.sleep(delta)
            prev_ts = ev.timestamp_s
            body = ev.to_dict()
            if signatures and ev.event_id in signatures:
                body["signature"] = signatures[ev.event_id]
            info = client.publish(topic, json.dumps(body), qos=1, retain=False)
            info.wait_for_publish(timeout=5.0)
            published += 1
    finally:
        client.loop_stop()
        client.disconnect()
    return published


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify vision CSV and emit EmergencyEvents.")
    parser.add_argument("--frames-csv", required=True)
    parser.add_argument("--dispatch-json", default="vision_systems/sample_dispatch.json")
    parser.add_argument("--camera-id", default="cam_j1_west")
    parser.add_argument("--approach", default="EW")
    parser.add_argument("--out-jsonl", default=None)
    parser.add_argument("--mqtt-broker", default=None)
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-topic", default="greencorridor/emergency")
    parser.add_argument("--realtime-scale", type=float, default=0.0, help="0=burst, 1.0=real-time")
    parser.add_argument("--journal", default="data/greencorridor_journal.sqlite3")
    parser.add_argument("--no-journal", action="store_true")
    parser.add_argument("--sign", action="store_true", help="Sign events with Ed25519")
    parser.add_argument("--sync-pg", action="store_true", help="Drain local journal into PostgreSQL")
    args = parser.parse_args()

    dispatches = load_dispatch_records(args.dispatch_json)
    candidates = load_candidates_from_csv(args.frames_csv, args.camera_id, args.approach)

    journal = None
    if not args.no_journal:
        from infra.journal import LocalJournal
        journal = LocalJournal(args.journal)

    priv_key = None
    if args.sign:
        from infra.signing import ensure_keypair
        priv_key, _ = ensure_keypair()

    all_events: list[EmergencyEvent] = []
    signatures: dict[str, str] = {}

    try:
        for cand in candidates:
            ver = verify_candidate(cand, dispatches)
            print("VERIFICATION:", json.dumps(ver.to_dict()))
            if journal is not None:
                journal.record_verification(ver)
            if ver.accepted:
                planned = plan_corridor_events(ver)
                for ev in planned:
                    sig = None
                    if priv_key is not None:
                        from infra.signing import sign_payload
                        sig = sign_payload(ev.to_dict(), priv_key)
                        signatures[ev.event_id] = sig
                    if journal is not None:
                        journal.record_event(ev, ver.verification_id, ver.trace_id, sig)
                    all_events.append(ev)

        if not candidates:
            print("VERIFICATION: no candidate_start events found in CSV (0 requests emitted).")

        if args.out_jsonl:
            out = write_jsonl(all_events, args.out_jsonl)
            print(f"Wrote {len(all_events)} events -> {out}")

        if args.mqtt_broker and all_events:
            n = publish_mqtt(
                all_events,
                broker=args.mqtt_broker,
                port=args.mqtt_port,
                topic=args.mqtt_topic,
                realtime_scale=args.realtime_scale,
                signatures=signatures if args.sign else None,
            )
            print(f"Published {n} events -> mqtt://{args.mqtt_broker}:{args.mqtt_port}/{args.mqtt_topic}")

        if args.sync_pg and journal is not None:
            from infra.db_sync import sync_once
            try:
                res = sync_once(journal)
                print("PG SYNC:", json.dumps(res))
            except Exception as exc:
                print(f"PG SYNC DEFERRED (buffered in SQLite WAL): {exc}")
    finally:
        if journal is not None:
            journal.close()


if __name__ == "__main__":
    main()