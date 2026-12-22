"""Offline candidate detection only. No MQTT or signal-control access."""
import argparse
import csv
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent / "local"
MEDIA = "https://upload.wikimedia.org/wikipedia/commons/"
MODEL = "yolov8m-oiv7.pt"
USER_AGENT = "GreenCorridor/1.0 (Simulation Study; https://github.com/Tanu-coder-hash/GreenCorridor)"
ASSETS = {
    MODEL: (
        "https://github.com/ultralytics/assets/releases/download/v8.3.0/" + MODEL,
        "21ffa3718c577ac23e708e4c0544c49a20682efa03914d5f816166b54e8fd3fe",
    ),
    "edinburgh.webm": (
        MEDIA + "d/d0/Ambulance_responding_sirens_in_Edinburgh_(2019).webm",
        "7d2a23e016b1a1bee0578f7232f5110a86aa9a444bbc6ac04168d6341977f1e9",
    ),
    "poznan.webm": (
        MEDIA + "9/99/Ambulance_responding_sirens,_in_Poznan_(2019).webm",
        "c0d72c5debe81028ca629d7db786b2702d5c49fe12b0692062eb3fcf593bcf04",
    ),
}


def asset(name):
    url, expected = ASSETS[name]
    ROOT.mkdir(exist_ok=True)
    target = ROOT / name
    file = target if target.exists() else target.with_suffix(".part")
    if file != target:
        print("Downloading", name, flush=True)
        req = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(req, timeout=90) as src, file.open("wb") as out:
            shutil.copyfileobj(src, out)
    with file.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch. Remove {file} and retry with the official asset.")
    if file != target:
        file.replace(target)
    return target


def overlap(a, b):
    def area(r):
        return max(0, r[2] - r[0]) * max(0, r[3] - r[1])

    common = area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
    return common / max(1, area(a) + area(b) - common)


class Candidate:
    """One vehicle per demo. Reset on ambiguity, spatial jump or five missing frames."""

    def __init__(self):
        self.box = None
        self.history = []
        self.active = False

    def update(self, detections):
        hits = [box for box, score in detections if score >= 0.60]
        if len(hits) > 1:
            self.__init__()
            return False
        if hits:
            if self.box is not None and overlap(self.box, hits[0]) < 0.30:
                self.__init__()
            self.box = hits[0]
        self.history = (self.history + [bool(hits)])[-5:]
        if not any(self.history):
            self.box = None
        ready = sum(self.history) >= 3
        event = ready and not self.active
        self.active = ready
        return event


def ambulance_boxes(frame, network, names, ambulance, device):
    """Read the ambulance channel before the standard winning-class filter.
    A van and an ambulance can describe the same box. Keep both scores visible.
    """
    import cv2
    import torch
    from torchvision.ops import box_convert, nms

    # Fixed 960x540 -> 640x360, letterboxed to stride 32.
    scaled = cv2.resize(frame, (640, 360))
    image = cv2.copyMakeBorder(scaled, 12, 12, 0, 0, cv2.BORDER_CONSTANT, value=(114,) * 3)
    tensor = torch.from_numpy(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    tensor = tensor.to(device).permute(2, 0, 1).unsqueeze(0).contiguous().float() / 255
    with torch.inference_mode():
        raw = network(tensor)[0][0]
        if raw.ndim != 2 or raw.shape[0] != 4 + len(names):
            raise ValueError("Unexpected YOLOv8 detection head")
        rows = raw[:, raw[4 + ambulance] >= 0.25].T.cpu()
        if not len(rows):
            return []
        rects = box_convert(rows[:, :4], "cxcywh", "xyxy")
        rects[:, [1, 3]] -= 12
        rects *= 1.5
        rects[:, 0::2].clamp_(0, 959)
        rects[:, 1::2].clamp_(0, 539)
        scores = rows[:, 4 + ambulance]
        out = []
        for j in nms(rects, scores, 0.5).tolist():
            top = int(rows[j, 4:].argmax())
            out.append((rects[j].round().int().tolist(), float(scores[j]), names[top], float(rows[j, 4 + top])))
        return out


def run(clip, device, excerpt=False, video=None):
    if device == "cpu":
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    import cv2
    import numpy as np
    import torch

    cv2.setNumThreads(1)
    from ultralytics import YOLO

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. Check your PyTorch build or select --device cpu.")
    if device == "cpu":
        torch.set_num_threads(1)

    hardware = torch.cuda.get_device_name(0) if device == "cuda" else "CPU"
    print("Running on", hardware, flush=True)
    model = YOLO(str(asset(MODEL)))
    ambulance = next(i for i, name in model.names.items() if name.lower() == "ambulance")
    network = model.model.to(device).eval()

    if device == "cuda":
        with torch.inference_mode():
            network(torch.zeros((1, 3, 384, 640), device=device))
        torch.cuda.synchronize()

    if video:
        video_path = Path(video).resolve()
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")
        clip_name = video_path.stem
        source_ref = str(video_path)
        credit = "Local test video (verify source attribution separately)."
        banner_credit = "local video"
    else:
        video_path = asset(clip + ".webm")
        clip_name = clip
        source_ref = ASSETS[clip + ".webm"][0]
        credit = "Kevin.B, Wikimedia Commons, CC BY-SA 4.0. Resized, muted and annotated."
        banner_credit = "Kevin.B / Wikimedia Commons / CC BY-SA 4.0 | annotated"

    stream = cv2.VideoCapture(str(video_path))
    ROOT.mkdir(exist_ok=True)
    folder = ROOT / (clip_name + "-" + device + "-" + str(time.time_ns()))
    folder.mkdir()
    tracker = Candidate()
    best = count = total = 0
    events = []
    infer_ms = []
    writer = None
    try:
        fps = stream.get(cv2.CAP_PROP_FPS)
        if not stream.isOpened() or not (0 < fps < 240):
            raise ValueError("Video could not be opened or has invalid FPS")
        with (folder / "frames.csv").open("w", newline="") as f:
            log = csv.writer(f)
            log.writerow(["frame", "source_ms", "max_confidence", "candidate_start", "boxes_xyxy_score_top_label_top_score"])
            while True:
                ok, frame = stream.read()
                if not ok:
                    break
                ms = round(stream.get(cv2.CAP_PROP_POS_MSEC))
                if excerpt and ms < 8000:
                    continue
                if excerpt and ms >= 10000:
                    break
                frame = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
                if writer is None:
                    writer = cv2.VideoWriter(
                        str(folder / "annotated.mp4"),
                        cv2.VideoWriter_fourcc(*"mp4v"),
                        fps,
                        (960, 540),
                    )
                    if not writer.isOpened():
                        raise RuntimeError("MP4 writer unavailable")

                if device == "cuda":
                    torch.cuda.synchronize()
                t0 = time.perf_counter()
                details = ambulance_boxes(frame, network, model.names, ambulance, device)
                if device == "cuda":
                    torch.cuda.synchronize()
                infer_ms.append((time.perf_counter() - t0) * 1000.0)

                boxes = [(r, s) for r, s, _, _ in details]
                score = max((s for _, s in boxes), default=0)
                event = tracker.update(boxes)
                if event:
                    events.append(ms)
                log.writerow([total, ms, round(score, 5), int(event), json.dumps(details)])
                total += 1
                count += bool(boxes)
                for (x, y, x2, y2), prob, top, top_score in details:
                    cv2.rectangle(frame, (x, y), (x2, y2), (0, 255, 185), 3)
                    caption = f"Ambulance {prob:.2f} | top: {top} {top_score:.2f}"
                    left, base = max(5, min(x, 435)), y - 8 if y >= 65 else 58
                    cv2.rectangle(frame, (left - 4, base - 23), (left + 503, base + 5), (34, 30, 16), -1)
                    cv2.putText(
                        frame,
                        caption,
                        (left, base),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.64,
                        (0, 255, 185),
                        2,
                        cv2.LINE_AA,
                    )
                cv2.rectangle(frame, (0, 0), (960, 29), (34, 30, 16), -1)
                label = "CANDIDATE" if tracker.active else "OBSERVING"
                cv2.putText(
                    frame,
                    f"{label} | {clip_name} {ms} ms | {banner_credit}",
                    (9, 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.51,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )
                writer.write(frame)
                if score > best:
                    best = score
                    if not cv2.imwrite(str(folder / "best.jpg"), frame):
                        raise RuntimeError("Cannot save preview")
    finally:
        stream.release()
        if writer is not None:
            writer.release()
    if not total:
        raise RuntimeError("No frames decoded")

    p50, p95, p99 = [round(float(x), 2) for x in np.percentile(infer_ms, [50, 95, 99])]
    mean_ms = round(float(np.mean(infer_ms)), 2)
    summary = dict(
        clip=clip_name,
        excerpt=excerpt,
        device=hardware,
        model=MODEL,
        frames=total,
        frames_with_box=count,
        peak_score=round(best, 5),
        candidate_start_ms=events,
        inference_ms=dict(
            mean=mean_ms,
            p50=p50,
            p95=p95,
            p99=p99,
            fps=round(1000.0 / mean_ms, 2) if mean_ms > 0 else 0.0,
        ),
        source=source_ref,
        credit=credit,
    )
    report = json.dumps(summary, indent=2)
    (folder / "summary.json").write_text(report, encoding="utf-8")
    print(report, folder, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--clip", choices=["edinburgh", "poznan"], default="edinburgh")
    parser.add_argument("--video", default=None, help="Optional local video path (overrides --clip)")
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    parser.add_argument("--excerpt", action="store_true", help="Inspect seconds 8 to 10 only")
    args = parser.parse_args()
    run(args.clip, args.device, args.excerpt, args.video)