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
    parser.add_argument("--timesteps", type=int, default=75000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--rou", default="data/corridor_med.rou.xml")
    parser.add_argument(
        "--rou-list",
        default=None,
        help="Comma-separated route files to rotate across episodes (overrides --rou).",
    )
    parser.add_argument("--net", default="traffic_ml/sumo_net/corridor.net.xml")
    parser.add_argument("--episode-duration-s", type=int, default=300)
    parser.add_argument("--lr", type=float, default=5e-4)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--buffer-size", type=int, default=100000)
    parser.add_argument("--switch-penalty", type=float, default=0.2)
    parser.add_argument("--amb-delay-weight", type=float, default=2.0)
    parser.add_argument("--amb-depart-min", type=float, default=30.0)
    parser.add_argument("--amb-depart-max", type=float, default=90.0)
    parser.add_argument("--out-model", default="models/dqn_corridor_v2.zip")
    parser.add_argument("--out-manifest", default="docs/dqn_manifest_v2.json")
    args = parser.parse_args()

    rou_paths = (
        [Path(x.strip()) for x in args.rou_list.split(",") if x.strip()]
        if args.rou_list
        else [Path(args.rou)]
    )
    net_path = Path(args.net)
    if not net_path.exists():
        raise FileNotFoundError(f"Missing network file: {net_path}. Run netconvert first.")
    for rp in rou_paths:
        if not rp.exists():
            raise FileNotFoundError(f"Missing route file: {rp}. Run demand_replay first.")

    model_path = Path(args.out_model)
    manifest_path = Path(args.out_manifest)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    env = CorridorDQNEnv(
        rou_file=rou_paths[0],
        rou_files=rou_paths,
        net_file=net_path,
        episode_duration_s=args.episode_duration_s,
        seed=args.seed,
        amb_depart_range=(args.amb_depart_min, args.amb_depart_max),
        switch_penalty=args.switch_penalty,
        amb_delay_weight=args.amb_delay_weight,
    )
    try:
        model = DQN(
            "MlpPolicy",
            env,
            learning_rate=args.lr,
            buffer_size=args.buffer_size,
            learning_starts=2000,
            batch_size=args.batch_size,
            gamma=0.99,
            target_update_interval=1000,
            train_freq=4,
            exploration_fraction=0.35,
            exploration_final_eps=0.05,
            policy_kwargs={"net_arch": [128, 128]},
            seed=args.seed,
            verbose=1,
        )
        model.learn(total_timesteps=args.timesteps)
        model.save(str(model_path))

        eval_rewards: dict[str, float] = {}
        for idx, rp in enumerate(rou_paths):
            obs, _ = env.reset(seed=args.seed + 999 + idx, options={"rou_file": rp})
            ep_reward = 0.0
            while True:
                action, _ = model.predict(obs, deterministic=True)
                obs, reward, terminated, truncated, _ = env.step(int(action))
                ep_reward += reward
                if terminated or truncated:
                    break
            eval_rewards[rp.name] = round(ep_reward, 3)
    finally:
        env.close()

    manifest = {
        "algorithm": "DQN",
        "version": "v2",
        "model_path": str(model_path).replace("\\", "/"),
        "sha256": file_sha256(model_path),
        "timesteps": args.timesteps,
        "seed": args.seed,
        "train_rou_files": [str(p).replace("\\", "/") for p in rou_paths],
        "obs_dim": OBS_DIM,
        "n_actions": N_ACTIONS,
        "reward_params": {
            "switch_penalty": args.switch_penalty,
            "amb_delay_weight": args.amb_delay_weight,
            "queue_divisor": 30.0,
            "wait_divisor": 600.0,
            "amb_depart_range": [args.amb_depart_min, args.amb_depart_max],
        },
        "hyperparams": {
            "learning_rate": args.lr,
            "batch_size": args.batch_size,
            "buffer_size": args.buffer_size,
            "net_arch": [128, 128],
            "target_update_interval": 1000,
        },
        "eval_rewards": eval_rewards,
        "python_version": platform.python_version(),
        "sumo_version": get_sumo_version(),
        "gymnasium_version": gymnasium.__version__,
        "sb3_version": stable_baselines3.__version__,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="ascii")
    print(f"Saved model: {model_path}")
    print(f"Saved manifest: {manifest_path}")
    print(f"Eval rewards: {eval_rewards}")


if __name__ == "__main__":
    main()
