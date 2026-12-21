from __future__ import annotations

import argparse
import random

from hypothesis import given, settings, strategies as st

from contracts.schemas import EmergencyEvent, JUNCTIONS, Phase
from traffic_ml.safety_monitor import EmergencyEventDeduplicator, SafetyConfig, SafetyMonitor


def test_clearance_latency_7_8s() -> None:
    cfg = SafetyConfig(min_green_s=5.0, yellow_s=3.0, all_red_s=2.0)
    mon = SafetyMonitor("J1", config=cfg, initial_phase=Phase.EW_GREEN)
    t = 0.0
    for _ in range(22):
        mon.step(Phase.EW_GREEN, dt=0.1)
        t += 0.1
    assert mon.phase == Phase.EW_GREEN
    switch_start = t
    while mon.phase != Phase.NS_GREEN:
        mon.step(Phase.NS_GREEN, dt=0.1)
        t += 0.1
    assert abs((t - switch_start) - 7.8) < 1e-6
    assert mon.violations == []


def test_uninterruptible_yellow_and_all_red() -> None:
    cfg = SafetyConfig(min_green_s=5.0, yellow_s=3.0, all_red_s=2.0)
    mon = SafetyMonitor("J1", config=cfg, initial_phase=Phase.EW_GREEN)
    for _ in range(5):
        mon.step(Phase.EW_GREEN, dt=1.0)
    mon.step(Phase.NS_GREEN, dt=1.0)
    assert mon.phase == Phase.EW_YELLOW
    mon.step(Phase.EW_GREEN, dt=1.0, preempt_active=True)
    assert mon.phase == Phase.EW_YELLOW
    mon.step(Phase.EW_GREEN, dt=1.0, preempt_active=True)
    assert mon.phase == Phase.EW_YELLOW
    mon.step(Phase.EW_GREEN, dt=1.0, preempt_active=True)
    assert mon.phase == Phase.ALL_RED
    mon.step(Phase.EW_GREEN, dt=1.0, preempt_active=True)
    assert mon.phase == Phase.ALL_RED
    mon.step(Phase.EW_GREEN, dt=1.0, preempt_active=True)
    assert mon.phase == Phase.NS_GREEN
    assert mon.violations == []


def test_event_deduplication_and_cancel() -> None:
    dedup = EmergencyEventDeduplicator(ttl_s=20.0)
    ev1 = EmergencyEvent("e1", "amb_0", JUNCTIONS, "J1", 10.0, 5.0, "ACTIVE")
    ev_dup = EmergencyEvent("e1", "amb_0", JUNCTIONS, "J1", 9.0, 5.5, "ACTIVE")
    ev_cancel = EmergencyEvent("e2", "amb_0", JUNCTIONS, "J1", 0.0, 8.0, "CANCEL")
    ev_stale = EmergencyEvent("e3", "amb_0", JUNCTIONS, "J1", 5.0, 6.0, "ACTIVE")

    assert dedup.ingest(ev1, 5.0) is True
    assert dedup.ingest(ev_dup, 5.5) is False
    assert dedup.active_for_junction("J1", 6.0) == ev1
    assert dedup.ingest(ev_cancel, 8.0) is True
    assert dedup.active_for_junction("J1", 8.0) is None
    assert dedup.ingest(ev_stale, 9.0) is False


@settings(max_examples=200, deadline=None)
@given(
    requests=st.lists(
        st.tuples(
            st.sampled_from([Phase.EW_GREEN, Phase.NS_GREEN, Phase.ALL_RED, None]),
            st.booleans(),
        ),
        min_size=1,
        max_size=80,
    )
)
def test_hypothesis_no_safety_violations(requests: list[tuple[Phase | None, bool]]) -> None:
    mon = SafetyMonitor("J2")
    for req, preempt in requests:
        mon.step(req, dt=1.0, preempt_active=preempt)
    assert mon.violations == []


def run_stress_sequences(num_sequences: int = 100000, seed: int = 42) -> None:
    rng = random.Random(seed)
    cfg = SafetyConfig()
    choices = (Phase.EW_GREEN, Phase.NS_GREEN, Phase.EW_YELLOW, Phase.ALL_RED, None)
    for _ in range(num_sequences):
        mon = SafetyMonitor("J1", config=cfg)
        for _ in range(10):
            mon.step(rng.choice(choices), dt=1.0, preempt_active=rng.random() < 0.25)
        if mon.violations:
            raise AssertionError(f"Safety violation detected: {mon.violations[0]}")
    print(f"PASS: {num_sequences} randomized sequences verified with zero violations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sequences", type=int, default=100000)
    args = parser.parse_args()
    run_stress_sequences(args.sequences)
