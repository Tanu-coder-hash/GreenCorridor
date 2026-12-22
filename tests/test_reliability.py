from __future__ import annotations

from pathlib import Path

from contracts.schemas import EmergencyEvent, JUNCTIONS
from infra.journal import LocalJournal
from infra.signing import ensure_keypair, sign_payload, verify_payload
from traffic_ml.safety_monitor import EmergencyEventDeduplicator
from vision_systems.coordinator import plan_corridor_events
from vision_systems.verifier import CameraCandidate, DispatchRecord, verify_candidate


def test_ed25519_signing_and_tamper_detection(tmp_path: Path) -> None:
    priv, pub = ensure_keypair(tmp_path / "keys")
    payload = {
        "event_id": "ev_sign_1",
        "vehicle_id": "amb_0",
        "target_junction": "J1",
        "eta_s": 15.0,
        "timestamp_s": 42.0,
        "status": "ACTIVE",
    }
    sig = sign_payload(payload, priv)
    assert verify_payload(payload, sig, pub) is True

    tampered = dict(payload, target_junction="J3")
    assert verify_payload(tampered, sig, pub) is False


def test_sqlite_journal_idempotency_and_sync_tracking(tmp_path: Path) -> None:
    journal = LocalJournal(tmp_path / "journal.sqlite3")
    dispatch = [
        DispatchRecord("trip_1", "amb_0", "cam_j1_west", "EW", JUNCTIONS, 5000, 15000, 42.0)
    ]
    ver = verify_candidate(CameraCandidate("cam_j1_west", "EW", 9405, 0.72), dispatch)
    assert journal.record_verification(ver) is True
    assert journal.record_verification(ver) is False  # Duplicate ignored

    events = plan_corridor_events(ver)
    for ev in events:
        assert journal.record_event(ev, ver.verification_id, ver.trace_id) is True
        assert journal.record_event(ev, ver.verification_id, ver.trace_id) is False

    assert journal.counts()["events_unsynced"] == 9
    journal.mark_events_synced([e.event_id for e in events])
    journal.mark_verifications_synced([ver.verification_id])
    assert journal.counts()["events_unsynced"] == 0
    assert journal.counts()["verifications_unsynced"] == 0
    journal.close()


def test_ten_x_duplicate_and_out_of_order_cancel_drill() -> None:
    dedup = EmergencyEventDeduplicator(ttl_s=20.0)
    active = EmergencyEvent("ev_dup", "amb_0", JUNCTIONS, "J1", 12.0, 50.0, "ACTIVE")

    # 10x duplicate delivery must only accept once
    accepted = [dedup.ingest(active, sim_time_s=50.0) for _ in range(10)]
    assert sum(accepted) == 1

    # Cancel at t=55 clears priority; stale ACTIVE from t=52 arriving late must be rejected
    cancel = EmergencyEvent("ev_cancel", "amb_0", JUNCTIONS, "J1", 0.0, 55.0, "CANCEL")
    stale = EmergencyEvent("ev_stale", "amb_0", JUNCTIONS, "J1", 10.0, 52.0, "ACTIVE")
    assert dedup.ingest(cancel, sim_time_s=55.0) is True
    assert dedup.active_for_junction("J1", sim_time_s=55.0) is None
    assert dedup.ingest(stale, sim_time_s=56.0) is False
    assert dedup.active_for_junction("J1", sim_time_s=56.0) is None


def test_ambiguous_dispatch_and_ttl_expiry_drill() -> None:
    overlapping = [
        DispatchRecord("trip_a", "amb_0", "cam_j1_west", "EW", JUNCTIONS, 5000, 15000, 42.0),
        DispatchRecord("trip_b", "amb_1", "cam_j1_west", "EW", JUNCTIONS, 8000, 18000, 44.0),
    ]
    ver = verify_candidate(CameraCandidate("cam_j1_west", "EW", 9405, 0.85), overlapping)
    assert ver.accepted is False
    assert ver.reason.startswith("ambiguous_dispatch")

    dedup = EmergencyEventDeduplicator(ttl_s=20.0)
    ev = EmergencyEvent("ev_ttl", "amb_0", JUNCTIONS, "J2", 15.0, 40.0, "ACTIVE")
    assert dedup.ingest(ev, sim_time_s=40.0) is True
    assert dedup.active_for_junction("J2", sim_time_s=61.0) is None