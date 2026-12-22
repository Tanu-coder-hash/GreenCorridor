"""Durable local SQLite WAL journal for verifications and EmergencyEvents."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contracts.schemas import EmergencyEvent
from vision_systems.verifier import VerificationResult

DEFAULT_JOURNAL_PATH = Path("data/greencorridor_journal.sqlite3")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalJournal:
    def __init__(self, db_path: str | Path = DEFAULT_JOURNAL_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS verifications (
                verification_id TEXT PRIMARY KEY,
                trace_id TEXT NOT NULL,
                trip_id TEXT,
                vehicle_id TEXT,
                camera_id TEXT NOT NULL,
                detected_ms INTEGER NOT NULL,
                confidence REAL NOT NULL,
                accepted INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL,
                synced INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                verification_id TEXT,
                trace_id TEXT,
                vehicle_id TEXT NOT NULL,
                target_junction TEXT NOT NULL,
                eta_s REAL NOT NULL,
                timestamp_s REAL NOT NULL,
                status TEXT NOT NULL,
                confidence REAL NOT NULL,
                source TEXT NOT NULL,
                signature TEXT,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                synced INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self._conn.commit()

    def record_verification(self, ver: VerificationResult) -> bool:
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO verifications (
                verification_id, trace_id, trip_id, vehicle_id, camera_id,
                detected_ms, confidence, accepted, reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ver.verification_id,
                ver.trace_id,
                ver.trip_id,
                ver.vehicle_id,
                ver.camera_id,
                ver.detected_ms,
                ver.confidence,
                int(ver.accepted),
                ver.reason,
                _utc_now(),
            ),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def record_event(
        self,
        event: EmergencyEvent,
        verification_id: str | None = None,
        trace_id: str | None = None,
        signature: str | None = None,
    ) -> bool:
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO events (
                event_id, verification_id, trace_id, vehicle_id, target_junction,
                eta_s, timestamp_s, status, confidence, source,
                signature, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                verification_id,
                trace_id,
                event.vehicle_id,
                event.target_junction,
                event.eta_s,
                event.timestamp_s,
                event.status,
                event.confidence,
                event.source,
                signature,
                json.dumps(event.to_dict()),
                _utc_now(),
            ),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def unsynced_verifications(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM verifications WHERE synced = 0 ORDER BY created_at ASC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def unsynced_events(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM events WHERE synced = 0 ORDER BY created_at ASC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_verifications_synced(self, ids: list[str]) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        self._conn.execute(
            f"UPDATE verifications SET synced = 1 WHERE verification_id IN ({marks})",
            ids,
        )
        self._conn.commit()

    def mark_events_synced(self, ids: list[str]) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        self._conn.execute(
            f"UPDATE events SET synced = 1 WHERE event_id IN ({marks})",
            ids,
        )
        self._conn.commit()

    def recent_verifications(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM verifications ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM events ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict[str, int]:
        v_tot = self._conn.execute("SELECT COUNT(*) FROM verifications").fetchone()[0]
        v_acc = self._conn.execute("SELECT COUNT(*) FROM verifications WHERE accepted = 1").fetchone()[0]
        v_rej = self._conn.execute("SELECT COUNT(*) FROM verifications WHERE accepted = 0").fetchone()[0]
        v_uns = self._conn.execute("SELECT COUNT(*) FROM verifications WHERE synced = 0").fetchone()[0]
        e_tot = self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        e_uns = self._conn.execute("SELECT COUNT(*) FROM events WHERE synced = 0").fetchone()[0]
        return {
            "verifications_total": v_tot,
            "verifications_accepted": v_acc,
            "verifications_rejected": v_rej,
            "verifications_unsynced": v_uns,
            "events_total": e_tot,
            "events_unsynced": e_uns,
        }

    def close(self) -> None:
        self._conn.close()