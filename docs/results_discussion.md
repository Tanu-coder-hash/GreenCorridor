# GreenCorridor Results Discussion

## Evaluation Scope
- Baseline matrix (`docs/experiment_report.json`): 180 runs across 3 demand levels (`low`, `med`, `high`), 3 controllers (`fixed`, `queue`, `dqn` v1), 2 priority modes (`none`, `coordinated`), and 10 seeds each.
- DQN v2 benchmark (`docs/experiment_report_dqn_v2.json`): 60 runs on the identical evaluation harness using the multi-demand 75,000-step model (`docs/dqn_manifest_v2.json`).
- Completion and safety: 10/10 ambulance completions and **0 safety violations** in every configuration (240 total evaluation runs).

## Key Findings
1. **Explicit coordinated preemption slashes ambulance travel time across all baselines.**
   - Under `med` demand: `fixed` drops from 120.5 s to 95.2 s (-21.0%), `queue` from 118.5 s to 94.4 s (-20.3%), and DQN v1 from 149.3 s to 97.2 s (-34.9%).
   - Under `high` demand: `fixed` drops from 127.5 s to 101.2 s (-20.6%), `queue` from 161.4 s to 110.3 s (-31.7%), and DQN v1 from 287.8 s to 164.6 s (-42.8%).
   - Free-flow theoretical minimum across the 1,200 m corridor at 13.89 m/s is 86.4 s.

2. **Multi-demand DQN v2 eliminates the single-demand failure mode.**
   - Baseline DQN v1 was trained for 25,000 steps on `med` demand only, with a binary stop penalty and no phase-switch penalty. Under `high` demand it saturated observations and thrashed phase changes (287.8 s without priority).
   - DQN v2 rotates across `low`, `med`, and `high` routes, randomizes ambulance departure (30-90 s), penalizes phase switches (`0.2`), and applies a continuous ambulance slowdown penalty (`2.0`) over 75,000 steps with a `[128, 128]` MLP.
   - Resulting reductions vs DQN v1:
     - `high|dqn|none`: 287.8 -> 151.2 s (-136.6 s, -47.5%), throughput +6.8 vehicles
     - `med|dqn|none`: 149.3 -> 97.0 s (-52.3 s, -35.0%), throughput +1.6 vehicles
     - `low|dqn|none`: 123.6 -> 94.0 s (-29.6 s, -23.9%), regular wait -25.1% (11.450 -> 8.573 s)
     - `high|dqn|coordinated`: 164.6 -> 141.8 s (-22.8 s, -13.9%), throughput +9.7 vehicles

3. **Implicit preemption narrows the gap between `none` and `coordinated` for DQN v2.**
   - Even with priority disabled, DQN v2 beats `fixed|none` and `queue|none` on ambulance travel time at `low` (94.0 vs 120.8 / 116.9 s) and `med` (97.0 vs 120.5 / 118.5 s), and beats `queue|none` at `high` (151.2 vs 161.4 s).
   - Adding explicit coordinated priority yields smaller marginal gains for DQN v2 (`low`: -0.9 s, `med`: -1.9 s, `high`: -9.4 s) because the RL policy already responds to `ambulance_present` and `ambulance_eta_s` in the state observation.

4. **Controller trade-off: regular-vehicle wait vs RL flexibility.**
   - `queue|coordinated` delivers the lowest average regular-vehicle wait across every demand level (`low`: 5.909 s, `med`: 8.170 s, `high`: 10.423 s).
   - Under `high` congestion with explicit priority, `fixed|coordinated` (101.2 s) and `queue|coordinated` (110.3 s) still beat `dqn_v2|coordinated` (141.8 s). A longer training budget or curriculum weighting heavy demand more strongly is a clear next improvement.
