"""FastAPI diagnostics and Prometheus metrics backed by the local SQLite WAL journal."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

from infra.journal import DEFAULT_JOURNAL_PATH, LocalJournal

JOURNAL_PATH = Path(os.getenv("GC_JOURNAL_PATH", str(DEFAULT_JOURNAL_PATH)))

app = FastAPI(title="GreenCorridor Backend Diagnostics", version="1.0.0")


def _open_journal() -> LocalJournal:
    return LocalJournal(JOURNAL_PATH)


@app.get("/health")
def health() -> dict[str, Any]:
    journal = _open_journal()
    try:
        counts = journal.counts()
        return {"status": "ok", "journal_path": str(JOURNAL_PATH), "counts": counts}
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