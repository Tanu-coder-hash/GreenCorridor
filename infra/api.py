"""FastAPI diagnostics, Prometheus metrics, and public sandbox API."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import psycopg
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest
from pydantic import BaseModel

from infra.db_sync import PG_SCHEMA_SQL
from infra.journal import DEFAULT_JOURNAL_PATH, LocalJournal
from infra.signing import ensure_keypair, sign_payload, verify_payload
from vision_systems.verifier import CameraCandidate, load_dispatch_records, verify_candidate

JOURNAL_PATH = Path(os.getenv("GC_JOURNAL_PATH", str(DEFAULT_JOURNAL_PATH)))
DISPATCH_PATH = Path(os.getenv("GC_DISPATCH_PATH", "vision_systems/sample_dispatch.json"))
KEY_DIR = Path(
    os.getenv(
        "GC_KEY_DIR",
        str(Path(tempfile.gettempdir()) / "greencorridor_ed25519"),
    )
)
PG_DSN = os.getenv("DATABASE_URL") or os.getenv("GC_PG_DSN") or ""

_raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

_state_lock = threading.Lock()
_replay_seen: set[str] = set()
_schema_initialized = False

app = FastAPI(title="GreenCorridor Backend Diagnostics", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class DemoVerifyRequest(BaseModel):
    scenario: Literal["verified", "duplicate", "tampered"]


def _open_journal() -> LocalJournal:
    return LocalJournal(JOURNAL_PATH)


def _get_keys() -> tuple[Any, Any]:
    return ensure_keypair(KEY_DIR)


def _load_sample_candidate() -> tuple[list[Any], Any, CameraCandidate]:
    dispatches = load_dispatch_records(DISPATCH_PATH)
    dispatch = dispatches[0]
    detected_ms = (
        9405
        if dispatch.window_start_ms <= 9405 <= dispatch.window_end_ms
        else (dispatch.window_start_ms + dispatch.window_end_ms) // 2
    )
    candidate = CameraCandidate(
        camera_id=dispatch.camera_id,
        approach=dispatch.approach,
        detected_ms=detected_ms,
        confidence=0.68,
        clip_name="edinburgh",
    )
    return dispatches, dispatch, candidate


def _ensure_pg_schema(conn: psycopg.Connection[Any]) -> None:
    global _schema_initialized
    if _schema_initialized:
        return
    with _state_lock:
        if _schema_initialized:
            return
        with conn.cursor() as cur:
            cur.execute(PG_SCHEMA_SQL)
        conn.commit()
        _schema_initialized = True


@app.get("/health")
def health() -> dict[str, Any]:
    journal = _open_journal()
    try:
        counts = journal.counts()
        return {
            "status": "ok",
            "journal_path": str(JOURNAL_PATH),
            "counts": counts,
            "postgres_configured": bool(PG_DSN),
        }
    finally:
        journal.close()


@app.get("/verifications")
def verifications(limit: int = 50) -> list[dict[str, Any]]:
    journal = _open_journal()
    try:
        return journal.recent_verifications(limit=limit)
    finally:
        journal.close()


@app.get("/rejections")
def rejections(limit: int = 50) -> list[dict[str, Any]]:
    journal = _open_journal()
    try:
        return [r for r in journal.recent_verifications(limit=limit * 2) if r["accepted"] == 0][:limit]
    finally:
        journal.close()


@app.get("/events")
def events(limit: int = 50) -> list[dict[str, Any]]:
    journal = _open_journal()
    try:
        return journal.recent_events(limit=limit)
    finally:
        journal.close()


@app.get("/metrics")
def metrics() -> Response:
    """Expose low-cardinality Prometheus metrics (no trip_id/event_id labels)."""
    journal = _open_journal()
    try:
        c = journal.counts()
    finally:
        journal.close()

    reg = CollectorRegistry()
    g_ver = Gauge("greencorridor_verifications", "Total verification decisions", ["outcome"], registry=reg)
    g_ver.labels(outcome="accepted").set(c["verifications_accepted"])
    g_ver.labels(outcome="rejected").set(c["verifications_rejected"])

    g_ev = Gauge("greencorridor_events_total", "Total journaled EmergencyEvents", registry=reg)
    g_ev.set(c["events_total"])

    g_uns = Gauge("greencorridor_journal_unsynced", "Records awaiting PostgreSQL sync", ["table"], registry=reg)
    g_uns.labels(table="verifications").set(c["verifications_unsynced"])
    g_uns.labels(table="events").set(c["events_unsynced"])

    return Response(content=generate_latest(reg), media_type=CONTENT_TYPE_LATEST)


@app.post("/demo/verify")
def demo_verify(req: DemoVerifyRequest) -> dict[str, Any]:
    """Public interactive sandbox using real verifier.py, signing.py, and Neon Postgres."""
    dispatches, dispatch, candidate = _load_sample_candidate()
    priv, pub = _get_keys()
    now = datetime.now(timezone.utc)
    target_j = dispatch.corridor_route[0] if dispatch.corridor_route else "J1"

    if req.scenario == "verified":
        result = verify_candidate(candidate, dispatches)
        event_payload = {
            "event_id": "demo_evt_edinburgh_j1",
            "verification_id": result.verification_id,
            "trace_id": result.trace_id,
            "vehicle_id": result.vehicle_id or dispatch.vehicle_id,
            "target_junction": target_j,
            "corridor_route": list(result.corridor_route),
            "eta_s": 12.0,
            "timestamp_s": dispatch.sim_start_s,
            "status": "EMERGENCY_APPROACHING",
            "confidence": candidate.confidence,
            "source": "cloud_demo",
        }
        sig = sign_payload(event_payload, priv)
        sig_ok = verify_payload(event_payload, sig, pub)

        storage = "memory"
        db_warning: str | None = None
        if PG_DSN:
            try:
                with psycopg.connect(PG_DSN, connect_timeout=10) as conn:
                    _ensure_pg_schema(conn)
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO verifications (
                                verification_id, trace_id, trip_id, vehicle_id, camera_id,
                                detected_ms, confidence, accepted, reason, created_at
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (verification_id) DO NOTHING
                            """,
                            (
                                "demo_ver_edinburgh",
                                result.trace_id,
                                result.trip_id,
                                result.vehicle_id,
                                result.camera_id,
                                result.detected_ms,
                                result.confidence,
                                True,
                                result.reason,
                                now,
                            ),
                        )
                        cur.execute(
                            """
                            INSERT INTO events (
                                event_id, verification_id, trace_id, vehicle_id, target_junction,
                                eta_s, timestamp_s, status, confidence, source,
                                signature, payload_json, created_at
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                            ON CONFLICT (event_id) DO NOTHING
                            """,
                            (
                                "demo_evt_edinburgh_j1",
                                "demo_ver_edinburgh",
                                result.trace_id,
                                event_payload["vehicle_id"],
                                target_j,
                                12.0,
                                dispatch.sim_start_s,
                                "EMERGENCY_APPROACHING",
                                candidate.confidence,
                                "cloud_demo",
                                sig,
                                json.dumps(event_payload),
                                now,
                            ),
                        )
                    conn.commit()
                storage = "neon-postgres"
            except Exception:
                storage = "memory-fallback"
                db_warning = "postgres_unavailable"

        return {
            "scenario": "verified",
            "accepted": result.accepted,
            "reason": result.reason,
            "signature_valid": sig_ok,
            "signature_preview": f"{sig[:24]}...",
            "corridor_wave": list(result.corridor_route),
            "verification": result.to_dict(),
            "storage": storage,
            **({"db_warning": db_warning} if db_warning else {}),
        }

    if req.scenario == "duplicate":
        result = verify_candidate(candidate, dispatches)
        replay_event_id = "demo_replay_edinburgh_j1"
        base_payload = {
            "event_id": replay_event_id,
            "vehicle_id": result.vehicle_id or dispatch.vehicle_id,
            "target_junction": target_j,
            "eta_s": 12.0,
            "timestamp_s": dispatch.sim_start_s,
            "status": "EMERGENCY_APPROACHING",
            "confidence": candidate.confidence,
            "source": "cloud_demo_replay",
        }
        sig = sign_payload(base_payload, priv)

        inserted = 0
        suppressed = 0
        storage = "memory"
        db_warning = None

        if PG_DSN:
            try:
                with psycopg.connect(PG_DSN, connect_timeout=10) as conn:
                    _ensure_pg_schema(conn)
                    with conn.cursor() as cur:
                        for _ in range(10):
                            cur.execute(
                                """
                                INSERT INTO events (
                                    event_id, verification_id, trace_id, vehicle_id, target_junction,
                                    eta_s, timestamp_s, status, confidence, source,
                                    signature, payload_json, created_at
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                                ON CONFLICT (event_id) DO NOTHING
                                RETURNING event_id
                                """,
                                (
                                    replay_event_id,
                                    None,
                                    result.trace_id,
                                    base_payload["vehicle_id"],
                                    target_j,
                                    12.0,
                                    dispatch.sim_start_s,
                                    "EMERGENCY_APPROACHING",
                                    candidate.confidence,
                                    "cloud_demo_replay",
                                    sig,
                                    json.dumps(base_payload),
                                    now,
                                ),
                            )
                            if cur.fetchone() is not None:
                                inserted += 1
                            else:
                                suppressed += 1
                    conn.commit()
                storage = "neon-postgres"
            except Exception:
                storage = "memory-fallback"
                db_warning = "postgres_unavailable"

        if storage != "neon-postgres":
            inserted = 0
            suppressed = 0
            with _state_lock:
                for _ in range(10):
                    if replay_event_id in _replay_seen:
                        suppressed += 1
                    else:
                        _replay_seen.add(replay_event_id)
                        inserted += 1

        return {
            "scenario": "duplicate",
            "accepted": True,
            "reason": "idempotent_duplicate_suppressed",
            "event_id": replay_event_id,
            "replays_sent": 10,
            "inserted": inserted,
            "suppressed": suppressed,
            "message": (
                f"Inserted {inserted} row and suppressed {suppressed} duplicate replays."
                if inserted
                else f"Event already exists — suppressed all {suppressed} duplicate replays."
            ),
            "storage": storage,
            **({"db_warning": db_warning} if db_warning else {}),
        }

    # scenario == "tampered": tests both Ed25519 signature tamper AND verifier.py rejection
    original_payload = {
        "event_id": "demo_evt_tampered",
        "vehicle_id": dispatch.vehicle_id,
        "target_junction": target_j,
        "eta_s": 12.0,
        "timestamp_s": dispatch.sim_start_s,
        "status": "EMERGENCY_APPROACHING",
        "confidence": candidate.confidence,
        "source": "cloud_demo",
    }
    valid_sig = sign_payload(original_payload, priv)
    tampered_payload = {**original_payload, "target_junction": "J3_SPOOFED"}
    sig_ok = verify_payload(tampered_payload, valid_sig, pub)

    low_conf_candidate = CameraCandidate(
        camera_id=dispatch.camera_id,
        approach=dispatch.approach,
        detected_ms=candidate.detected_ms,
        confidence=0.42,
        clip_name="unverified_clip",
    )
    verifier_rejection = verify_candidate(low_conf_candidate, dispatches)

    storage = "memory"
    db_warning = None
    if PG_DSN:
        try:
            with psycopg.connect(PG_DSN, connect_timeout=10) as conn:
                _ensure_pg_schema(conn)
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO verifications (
                            verification_id, trace_id, trip_id, vehicle_id, camera_id,
                            detected_ms, confidence, accepted, reason, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (verification_id) DO NOTHING
                        """,
                        (
                            "demo_ver_tampered",
                            verifier_rejection.trace_id,
                            None,
                            None,
                            verifier_rejection.camera_id,
                            verifier_rejection.detected_ms,
                            verifier_rejection.confidence,
                            False,
                            "invalid_ed25519_signature",
                            now,
                        ),
                    )
                conn.commit()
            storage = "neon-postgres"
        except Exception:
            storage = "memory-fallback"
            db_warning = "postgres_unavailable"

    return {
        "scenario": "tampered",
        "accepted": False,
        "reason": "invalid_ed25519_signature",
        "tampered_field": "target_junction",
        "original_value": target_j,
        "tampered_value": "J3_SPOOFED",
        "signature_valid": sig_ok,
        "verifier_check": verifier_rejection.to_dict(),
        "storage": storage,
        **({"db_warning": db_warning} if db_warning else {}),
    }