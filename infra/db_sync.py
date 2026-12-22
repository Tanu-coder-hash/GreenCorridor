"""Idempotent transfer from local SQLite WAL journal into PostgreSQL."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import psycopg

from infra.journal import DEFAULT_JOURNAL_PATH, LocalJournal

DEFAULT_PG_DSN = os.getenv(
    "GC_PG_DSN",
    "postgresql://greencorridor:greencorridor@localhost:5432/greencorridor",
)

PG_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS verifications (
    verification_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    trip_id TEXT,
    vehicle_id TEXT,
    camera_id TEXT NOT NULL,
    detected_ms INTEGER NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    accepted BOOLEAN NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    verification_id TEXT,
    trace_id TEXT,
    vehicle_id TEXT NOT NULL,
    target_junction TEXT NOT NULL,
    eta_s DOUBLE PRECISION NOT NULL,
    timestamp_s DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    source TEXT NOT NULL,
    signature TEXT,
    payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_junction_ts
    ON events (target_junction, timestamp_s);
"""


def sync_once(
    journal: LocalJournal,
    dsn: str = DEFAULT_PG_DSN,
    batch_size: int = 500,
) -> dict[str, int]:
    ver_rows = journal.unsynced_verifications(limit=batch_size)
    ev_rows = journal.unsynced_events(limit=batch_size)

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(PG_SCHEMA_SQL)
            for row in ver_rows:
                cur.execute(
                    """
                    INSERT INTO verifications (
                        verification_id, trace_id, trip_id, vehicle_id, camera_id,
                        detected_ms, confidence, accepted, reason, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (verification_id) DO NOTHING
                    """,
                    (
                        row["verification_id"],
                        row["trace_id"],
                        row["trip_id"],
                        row["vehicle_id"],
                        row["camera_id"],
                        row["detected_ms"],
                        row["confidence"],
                        bool(row["accepted"]),
                        row["reason"],
                        row["created_at"],
                    ),
                )
            for row in ev_rows:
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
                        row["event_id"],
                        row["verification_id"],
                        row["trace_id"],
                        row["vehicle_id"],
                        row["target_junction"],
                        row["eta_s"],
                        row["timestamp_s"],
                        row["status"],
                        row["confidence"],
                        row["source"],
                        row["signature"],
                        row["payload_json"],
                        row["created_at"],
                    ),
                )
        conn.commit()

    journal.mark_verifications_synced([r["verification_id"] for r in ver_rows])
    journal.mark_events_synced([r["event_id"] for r in ev_rows])
    return {"verifications_synced": len(ver_rows), "events_synced": len(ev_rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Drain local SQLite WAL journal into PostgreSQL.")
    parser.add_argument("--journal", default=str(DEFAULT_JOURNAL_PATH))
    parser.add_argument("--dsn", default=DEFAULT_PG_DSN)
    args = parser.parse_args()

    journal = LocalJournal(Path(args.journal))
    try:
        res = sync_once(journal, dsn=args.dsn)
        print("SYNC RESULT:", res)
        print("JOURNAL COUNTS:", journal.counts())
    finally:
        journal.close()


if __name__ == "__main__":
    main()