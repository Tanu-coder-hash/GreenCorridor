from __future__ import annotations

import json
import queue
import uuid
from pathlib import Path
from typing import Any

from contracts.schemas import EmergencyEvent, JUNCTIONS


def parse_emergency_event(payload: dict[str, Any]) -> EmergencyEvent:
    route_raw = payload.get("corridor_route", JUNCTIONS)
    return EmergencyEvent(
        event_id=str(payload["event_id"]),
        vehicle_id=str(payload["vehicle_id"]),
        corridor_route=tuple(str(x) for x in route_raw),
        target_junction=str(payload["target_junction"]),
        eta_s=float(payload["eta_s"]),
        timestamp_s=float(payload["timestamp_s"]),
        status=str(payload["status"]).upper(),
        confidence=float(payload.get("confidence", 1.0)),
        source=str(payload.get("source", "external")),
    )


class JsonlEventSource:
    """Replay EmergencyEvent JSON lines synchronized to simulation time."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        events: list[EmergencyEvent] = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                events.append(parse_emergency_event(json.loads(line)))
        self._events = sorted(events, key=lambda e: e.timestamp_s)
        self._idx = 0

    def poll(self, sim_time_s: float) -> list[EmergencyEvent]:
        ready: list[EmergencyEvent] = []
        while self._idx < len(self._events) and self._events[self._idx].timestamp_s <= sim_time_s:
            ready.append(self._events[self._idx])
            self._idx += 1
        return ready

    def close(self) -> None:
        pass


class MqttEventSource:
    """Consume EmergencyEvent JSON payloads from an MQTT broker via paho-mqtt 2.x."""

    def __init__(
        self,
        broker: str = "localhost",
        port: int = 1883,
        topic: str = "greencorridor/emergency",
        client_id: str | None = None,
    ) -> None:
        import paho.mqtt.client as mqtt

        self.topic = topic
        self._q: queue.Queue[EmergencyEvent] = queue.Queue()
        cid = client_id or f"greencorridor-runner-{uuid.uuid4().hex[:8]}"
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=cid,
        )
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.connect(broker, port, keepalive=60)
        self._client.loop_start()

    def _on_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if reason_code == 0:
            client.subscribe(self.topic, qos=1)

    def _on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            self._q.put(parse_emergency_event(payload))
        except Exception:
            pass

    def poll(self, sim_time_s: float) -> list[EmergencyEvent]:
        items: list[EmergencyEvent] = []
        while True:
            try:
                items.append(self._q.get_nowait())
            except queue.Empty:
                break
        return items

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()
