# GreenCorridor — Vision & Backend Stack (Engineer B)

Owns `vision_systems/` (offline ambulance candidate detection, tracking, and dispatch verification) and `infra/` (Mosquitto MQTT broker, local SQLite WAL journal, idempotent PostgreSQL sync, Ed25519 payload signing, FastAPI diagnostics/Prometheus metrics, Docker Compose, and MQTT load/fault drills).

> **Architecture boundary:** Only Engineer A's `traffic_ml/runner.py` writes signal states to SUMO via TraCI. Modules here only emit verified `EmergencyEvent` JSON payloads matching `contracts/schemas.py`.

## Prerequisites
- Python 3.12 (with `vision/.venv/cuda` for GPU detection or any Python 3.11/3.12 env for `infra/`)
- Docker Desktop (Compose v2+)

## Quick Start

```powershell
# 1. Install backend dependencies
python -m pip install -r infra/requirements.txt

# 2. Start Mosquitto (1883), PostgreSQL (5432), Prometheus (9090), Grafana (3000)
docker compose -f infra/docker-compose.yml up -d

# 3. Run unit and reliability tests (no SUMO or GPU required)
python -m pytest tests/test_vision_backend.py tests/test_reliability.py -v
```

## End-to-End Pipeline

```powershell
# Verify Edinburgh CUDA candidate -> SQLite WAL -> Ed25519 sign -> MQTT -> PostgreSQL sync
python -m vision_systems.coordinator `
  --frames-csv vision_systems/evidence/edinburgh-cuda-full/frames.csv `
  --dispatch-json vision_systems/sample_dispatch.json `
  --out-jsonl data/edinburgh_verified_events.jsonl `
  --mqtt-broker localhost `
  --sign --sync-pg
```

### Joint Demo with Engineer A (`traffic_ml/runner.py`)
1. Start the Docker stack (`docker compose -f infra/docker-compose.yml up -d`).
2. Start diagnostics API (`python -m uvicorn infra.api:app --host 0.0.0.0 --port 8088`).
3. Start Engineer A's runner subscribed to Mosquitto:
   ```powershell
   python -m traffic_ml.runner --rou data/corridor_med.rou.xml --controller queue --priority coordinated --duration-s 240 --amb-depart-s 40 --mqtt-broker localhost --mqtt-topic greencorridor/emergency --gui
   ```
4. Publish verified corridor events from another terminal:
   ```powershell
   python -m vision_systems.coordinator --frames-csv vision_systems/evidence/edinburgh-cuda-full/frames.csv --dispatch-json vision_systems/sample_dispatch.json --mqtt-broker localhost --realtime-scale 0.25 --sign --sync-pg
   ```
   *(Or run offline without Mosquitto using `--event-jsonl data/edinburgh_verified_events.jsonl`.)*

### Without SUMO (Mock Junction Verification)
```powershell
python -m infra.mock_junction --duration-s 15
```

## Measured Benchmarks (Local Laptop — RTX 3050 A Laptop GPU + Docker Desktop)

### Vision Inference (`yolov8m-oiv7.pt`, CUDA, full clips)
| Clip | Frames | Frames w/ Box | Peak Score | Candidate Start | Mean / p50 / p95 / p99 | FPS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Edinburgh | 320 | 25 | 0.68002 | `9405 ms` | `20.0 / 16.04 / 17.18 / 22.62 ms` | `50.0` |
| Poznan | 402 | 36 | 0.45776 | None (miss) | `19.16 / 16.00 / 17.28 / 30.77 ms` | `52.19` |

### Mosquitto MQTT Load Tests (`QoS 1`, 512-byte payload, single subscriber)
| Scenario | Sent / Received | Loss | Throughput | p50 / p95 / p99 Latency | Artifact |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 50 clients × 20 msgs | `1,000 / 1,000` | `0.0%` | `799.7 msgs/s` | `131.23 / 193.74 / 200.39 ms` | `docs/load_test_50.json` |
| 200 clients × 25 msgs | `5,000 / 5,000` | `0.0%` | `2,275.9 msgs/s` | `713.15 / 1077.12 / 1114.25 ms` | `docs/load_test_200.json` |

## Endpoints & Security Notes
- **Diagnostics API:** `http://localhost:8088/health`, `/verifications`, `/rejections`, `/events`, `/metrics`
- **Prometheus:** `http://localhost:9090` | **Grafana:** `http://localhost:3000` (`admin` / `admin`)
- **Ed25519 keys:** Generated locally under gitignored `secrets/ed25519/` on first `--sign` run.
- **Hardened ACLs:** See `infra/mosquitto/acl.example` for deny-by-default topic permissions.