# GreenCorridor

Ambulance priority simulation across three SUMO traffic signals (J1, J2, J3).

## Team Split
- **Engineer A (Traffic & ML):** `traffic_ml/` — SUMO network, safety monitor, fixed/queue/DQN controllers, demand replay, and evaluation.
- **Engineer B (Vision & Systems):** `vision_systems/` & `infra/` — detection/tracking, verification, MQTT broker, database buffering, and monitoring.
- **Shared Contracts:** `contracts/` — message schemas, timing constants, and reason codes.

## Local Folders (Not Committed)
- `data/` — traffic counts, video clips, generated route files
- `models/` — trained model checkpoints and weights
