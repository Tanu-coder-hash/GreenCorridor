"""Run from Windows with py -3.12 vision/start.py. No admin or activation needed."""
import argparse
from pathlib import Path
import subprocess
import sys
import venv

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    parser.add_argument("--clip", choices=["edinburgh", "poznan"], default="edinburgh")
    parser.add_argument("--excerpt", action="store_true", help="Inspect seconds 8 to 10 only")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        sys.exit("Run with Python 3.12 using py -3.12 vision/start.py")
    env = HERE / ".venv" / args.device
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.exists():
        print("Creating isolated Python environment", env, flush=True)
        venv.create(env, with_pip=True)

    def run(*cmd):
        subprocess.run([str(python), *cmd], cwd=HERE, check=True)

    variant = "cu128" if args.device == "cuda" else "cpu"
    index = "https://download.pytorch.org/whl/" + variant
    run("-m", "pip", "install", "--upgrade", "pip")
    run("-m", "pip", "install", "--index-url", index, "torch==2.8.0", "torchvision==0.23.0")
    run("-m", "pip", "install", "-r", "requirements.txt")
    run("-m", "pip", "check")
    run("-m", "unittest", "test_detect", "test_boxes")
    run("detect.py", "--clip", args.clip, "--device", args.device, *(["--excerpt"] if args.excerpt else []))


if __name__ == "__main__":
    main()
