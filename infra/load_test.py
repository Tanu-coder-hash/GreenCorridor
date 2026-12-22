"""MQTT throughput and end-to-end delivery latency benchmark for Mosquitto."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import paho.mqtt.client as mqtt


def run_benchmark(
    broker: str,
    port: int,
    topic: str,
    clients: int,
    msgs_per_client: int,
    qos: int = 1,
    payload_bytes: int = 512,
) -> dict[str, object]:
    total_expected = clients * msgs_per_client
    latencies_ms: list[float] = []
    lock = threading.Lock()
    done_event = threading.Event()
    sub_ready = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            client.subscribe(topic, qos=qos)
            sub_ready.set()

    def on_message(client, userdata, msg):
        now_ns = time.perf_counter_ns()
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            lat = (now_ns - int(data["sent_ns"])) / 1_000_000.0
        except Exception:
            return
        with lock:
            latencies_ms.append(lat)
            if len(latencies_ms) >= total_expected:
                done_event.set()

    sub = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"gc-load-sub-{uuid.uuid4().hex[:8]}",
    )
    sub.on_connect = on_connect
    sub.on_message = on_message
    sub.connect(broker, port, keepalive=60)
    sub.loop_start()
    if not sub_ready.wait(timeout=5.0):
        sub.loop_stop()
        sub.disconnect()
        raise RuntimeError("Subscriber failed to connect to Mosquitto.")

    pad_len = max(0, payload_bytes - 96)
    padding = "x" * pad_len
    pub_errors = 0
    err_lock = threading.Lock()

    def publisher_worker(worker_idx: int) -> int:
        nonlocal pub_errors
        pub = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"gc-load-pub-{worker_idx}-{uuid.uuid4().hex[:6]}",
        )
        sent = 0
        try:
            pub.connect(broker, port, keepalive=60)
            pub.loop_start()
            for seq in range(msgs_per_client):
                body = json.dumps(
                    {
                        "worker": worker_idx,
                        "seq": seq,
                        "sent_ns": time.perf_counter_ns(),
                        "pad": padding,
                    }
                )
                info = pub.publish(topic, body, qos=qos, retain=False)
                if qos == 1:
                    info.wait_for_publish(timeout=5.0)
                sent += 1
        except Exception:
            with err_lock:
                pub_errors += 1
        finally:
            pub.loop_stop()
            pub.disconnect()
        return sent

    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(clients, 200)) as pool:
        sent_counts = list(pool.map(publisher_worker, range(clients)))
    pub_elapsed = time.perf_counter() - t0

    done_event.wait(timeout=10.0)
    total_elapsed = time.perf_counter() - t0
    sub.loop_stop()
    sub.disconnect()

    sent_total = sum(sent_counts)
    received_total = len(latencies_ms)
    loss_pct = round(100.0 * max(0, sent_total - received_total) / max(1, sent_total), 3)
    if latencies_ms:
        p50, p95, p99 = [round(float(x), 2) for x in np.percentile(latencies_ms, [50, 95, 99])]
        max_ms = round(float(max(latencies_ms)), 2)
    else:
        p50 = p95 = p99 = max_ms = 0.0

    return {
        "broker": f"{broker}:{port}",
        "topic": topic,
        "clients": clients,
        "msgs_per_client": msgs_per_client,
        "qos": qos,
        "payload_bytes": payload_bytes,
        "sent": sent_total,
        "received": received_total,
        "publisher_errors": pub_errors,
        "loss_pct": loss_pct,
        "publish_duration_s": round(pub_elapsed, 3),
        "total_duration_s": round(total_elapsed, 3),
        "throughput_msg_s": round(received_total / max(0.001, total_elapsed), 1),
        "latency_ms": {"p50": p50, "p95": p95, "p99": p99, "max": max_ms},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="GreenCorridor MQTT load benchmark.")
    parser.add_argument("--broker", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--topic", default="greencorridor/loadtest")
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--msgs-per-client", type=int, default=20)
    parser.add_argument("--qos", type=int, choices=[0, 1], default=1)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    result = run_benchmark(
        broker=args.broker,
        port=args.port,
        topic=args.topic,
        clients=args.clients,
        msgs_per_client=args.msgs_per_client,
        qos=args.qos,
    )
    report = json.dumps(result, indent=2)
    print(report)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()