from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import gymnasium
import stable_baselines3
from stable_baselines3 import DQN

from traffic_ml.dqn_env import CorridorDQNEnv, N_ACTIONS, OBS_DIM


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_sumo_version() -> str:
    try:
        out = subprocess.check_output(["sumo", "--version"], text=True, stderr=subprocess.STDOUT)
        return out.splitlines()[0].strip()
    except Exception:
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description="Train shared-corridor DQN controller.")
    parser.add_argument("--timesteps", type=int, default=25000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--rou", default="data/corridor_med.rou.xml")
    parser.add_argument("--net", default="traffic_ml/sumo_net/corridor.net.xml")
    parser.add_argument("--episode-duration-s", type=int, default=300)
    parser.add_argument("--out-model", default="models/dqn_corridor.zip")
    parser.add_argument("--out-manifest", default="models/dqn_manifest.json")
    args = parser.parse_args()

    rou_path = Path(args.rou)
    net_path = Path(args.net)
    if not net_path.exists():
        raise FileNotFoundError(f"Missing network file: {net_path}. Run netconvert first.")
    if not rou_path.exists():
        raise FileNotFoundError(f"Missing route file: {rou_path}. Run demand_replay first.")

    model_path = Path(args.out_model)
    manifest_path = Path(args.out_manifest)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    env = CorridorDQNEnv(
        rou_file=rou_path,
        net_file=net_path,
        episode_duration_s=args.episode_duration_s,
        seed=args.seed,
    )
    try:
        model = DQN(
            "MlpPolicy",
            env,
            learning_rate=1e-3,
            buffer_size=50000,
            learning_starts=1000,
            batch_size=64,
            gamma=0.99,
            target_update_interval=500,
            train_freq=4,
            exploration_fraction=0.3,
            exploration_final_eps=0.05,
            seed=args.seed,
            verbose=1,
        )
        model.learn(total_timesteps=args.timesteps)
        model.save(str(model_path))

        obs, _ = env.reset(seed=args.seed + 999)
        eval_reward = 0.0
        while True:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, _ = env.step(int(action))
            eval_reward += reward
            if terminated or truncated:
                break
    finally:
        env.close()

    manifest = {
        "algorithm": "DQN",
        "model_path": str(model_path).replace("\\", "/"),
        "sha256": file_sha256(model_path),
        "timesteps": args.timesteps,
        "seed": args.seed,
        "train_rou": str(rou_path).replace("\\", "/"),
        "obs_dim": OBS_DIM,
        "n_actions": N_ACTIONS,
        "eval_reward": round(eval_reward, 3),
        "python_version": platform.python_version(),
        "sumo_version": get_sumo_version(),
        "gymnasium_version": gymnasium.__version__,
        "sb3_version": stable_baselines3.__version__,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="ascii")
    print(f"Saved model: {model_path}")
    print(f"Saved manifest: {manifest_path}")


if __name__ == "__main__":
    main()
