# GreenCorridor

Simulated ambulance green-corridor preemption across three SUMO traffic junctions (`J1`, `J2`, `J3`) with a formal phase-safety monitor, fixed/queue/DQN controllers, JSONL/MQTT event adapter, and a 240-run evaluation suite.

## Team Split
- **Engineer A (Traffic & ML):** `traffic_ml/` -- SUMO network, `SafetyMonitor`, `EmergencyEventDeduplicator`, fixed/queue/DQN controllers, synthetic demand replay, external event adapter, evaluation harness, and report figures.
- **Engineer B (Vision & Systems):** `vision_systems/` and `infra/` -- ambulance detection/tracking, verification, Mosquitto MQTT broker, buffering, and monitoring.
- **Shared Contracts:** `contracts/schemas.py` -- `EmergencyEvent`, `JunctionState`, `Phase`, and `JUNCTIONS = ("J1", "J2", "J3")`.

## Repository Layout
- `contracts/` -- shared schemas and timing contracts
- `traffic_ml/` -- SUMO network XMLs (`sumo_net/`), `safety_monitor.py`, `controllers.py`, `demand_replay.py`, `dqn_env.py`, `train_dqn.py`, `event_source.py`, `runner.py`, `evaluate.py`, plotting scripts
- `tests/` -- Hypothesis property checks (`test_safety_properties.py`), end-to-end smoke test (`test_runner_smoke.py`), event adapter tests (`test_event_source.py`)
- `docs/` -- `eval_summary.md`, `dqn_v2_comparison.md`, `results_discussion.md`, manifests, raw JSON reports, and `figures/`
- `vision_systems/`, `infra/` -- Engineer B workspace
- `data/`, `models/` -- local generated artifacts (gitignored)

## Quick Start (Engineer A Side)
Requirements: Python 3.11 and Eclipse SUMO (`sumo`, `netconvert` on `PATH`).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r traffic_ml/requirements.txt

# Generate synthetic route files (low, med, high)
python -m traffic_ml.demand_replay --mode synthetic --out-dir data

# Run safety property, smoke, and event-adapter tests
python -m pytest tests/test_safety_properties.py tests/test_runner_smoke.py tests/test_event_source.py -v
```

### Run Simulations
```powershell
# Headless or GUI with built-in ambulance event extraction
python -m traffic_ml.runner --rou data/corridor_med.rou.xml --controller queue --priority coordinated --duration-s 240 --amb-depart-s 40 --gui

# Replay external EmergencyEvent records from JSONL
python -m traffic_ml.runner --rou data/corridor_med.rou.xml --controller queue --priority coordinated --duration-s 240 --amb-depart-s 40 --event-jsonl path\to\events.jsonl --gui

# Subscribe to a live MQTT broker (single-writer TraCI authority stays in runner.py)
python -m traffic_ml.runner --rou data/corridor_med.rou.xml --controller queue --priority coordinated --duration-s 240 --amb-depart-s 40 --mqtt-broker localhost --mqtt-topic greencorridor/emergency --gui
```

### Train & Evaluate DQN v2
```powershell
python -m traffic_ml.train_dqn --timesteps 75000 --rou-list data/corridor_low.rou.xml,data/corridor_med.rou.xml,data/corridor_high.rou.xml --out-model models/dqn_corridor_v2.zip --out-manifest docs/dqn_manifest_v2.json
python -m traffic_ml.evaluate --controllers dqn --model models/dqn_corridor_v2.zip --out docs/experiment_report_dqn_v2.json
```

## External Event Contract (MQTT / JSONL)
- **Topic:** `greencorridor/emergency` (default broker `localhost:1883`, QoS 1)
- **Architecture rule:** Do not invoke TraCI outside `traffic_ml/runner.py`. Vision and infra modules only emit `EmergencyEvent` JSON objects consumed via `EmergencyEventDeduplicator` and `SafetyMonitor`.
- **Required fields:** `event_id` (str), `vehicle_id` (str), `target_junction` (`"J1" | "J2" | "J3"`), `eta_s` (float), `timestamp_s` (float), `status` (`"ACTIVE" | "CLEAR" | "CANCEL"`)
- **Optional fields:** `corridor_route` (list[str], defaults to `["J1", "J2", "J3"]`), `confidence` (float, default `1.0`), `source` (str, default `"external"`)

## Headline Results (240 Total Runs, 0 Safety Violations)
Full tables and analysis: [`docs/eval_summary.md`](docs/eval_summary.md), [`docs/dqn_v2_comparison.md`](docs/dqn_v2_comparison.md), and [`docs/results_discussion.md`](docs/results_discussion.md).

| Demand | Fixed (none / coord) | Queue (none / coord) | DQN v1 (none / coord) | DQN v2 (none / coord) |
| :--- | :---: | :---: | :---: | :---: |
| `low` | 120.8 s / 92.4 s | 116.9 s / 92.8 s | 123.6 s / 94.0 s | 94.0 s / 93.1 s |
| `med` | 120.5 s / 95.2 s | 118.5 s / 94.4 s | 149.3 s / 97.2 s | 97.0 s / 95.1 s |
| `high` | 127.5 s / 101.2 s | 161.4 s / 110.3 s | 287.8 s / 164.6 s | 151.2 s / 141.8 s |

Figures: `docs/figures/amb_travel_time.png`, `docs/figures/avg_vehicle_wait.png`, and `docs/figures/dqn_v1_vs_v2.png`.

> Note: `models/*.zip` checkpoints are gitignored; request `models/dqn_corridor_v2.zip` privately if testing `--controller dqn` locally.
