# Ambulance candidate detector

This is the camera part of the three-junction GreenCorridor simulation. It runs alone,
without SUMO, a broker, real cameras or a dispatch service. It cannot change signals.

## First run (Windows, PowerShell)

Open the cloned GreenCorridor folder in VS Code. Copy this entire vision folder into
the project root. From the root terminal run:

    py -3.12 vision/start.py

This creates vision/.venv/cuda, installs PyTorch 2.8.0 and torchvision 0.23.0 from the
official CUDA 12.8 wheel index, installs the vision requirements, checks dependencies,
runs nine offline tests, and analyzes Edinburgh. Allow several GB for downloads.
It leaves global Python and the default Python version alone. No PowerShell activation
or administrator rights are required. For VS Code select vision/.venv/cuda/Scripts/python.exe.
A CUDA error stops the run rather than silently switching to CPU.

For a second clip, use:

    py -3.12 vision/start.py --clip poznan

For a separate CPU environment, use:

    py -3.12 vision/start.py --device cpu

After setup, a repeat GPU run without installing dependencies uses:

    .\vision\.venv\cuda\Scripts\python.exe vision\detect.py --clip edinburgh

## Reading a run

Open the new folder printed under vision/local. Check annotated.mp4, frames.csv,
summary.json and, when a box was found, best.jpg. A CSV row records a zero-based
frame index, source time in milliseconds, best reported confidence (0 if absent),
a candidate start flag and all boxes in 960 x 540 output pixels with ambulance score, strongest class and its score.
The silent MP4 uses nominal frame rate. Use the CSV timestamps for replay.
The YOLOv8m Open Images V7 model uses 640-pixel inference. Only ambulance boxes at 0.25 or higher are shown.
A candidate needs three hits scoring at least 0.60 in five processed frames, with
consecutive qualifying boxes overlapping by at least 0.30 intersection over union.
Two qualifying boxes in one frame discard the track. This is a single-object heuristic.
Occlusion can cause a repeat event. Peak confidence is not accuracy.

Review the frames yourself. Record missed ambulances and false positives. Two
positive clips cannot establish recall, false-positive rates, or Bengaluru performance.
Never use a candidate as a priority request. A later module must verify approach,
time and an authorized simulated trip before requesting priority from the local monitor.

## Sharing and sources

Commit the vision folder sources only. Its .gitignore excludes environments, footage,
model weights and results. Do not distribute downloaded files as MIT-licensed code.
Each asset is downloaded over HTTPS and checked against a pinned SHA-256 before use.
If a hash fails, review the official source before replacing the local copy.

- [YOLOv8n Open Images V7](https://docs.ultralytics.com/datasets/detect/open-images-v7/),
  [Ultralytics licensing](https://www.ultralytics.com/license).
- [PyTorch wheel versions](https://pytorch.org/get-started/previous-versions/).
- Kevin.B, [Edinburgh](https://commons.wikimedia.org/wiki/File:Ambulance_responding_sirens_in_Edinburgh_%282019%29.webm)
  and [Poznan](https://commons.wikimedia.org/wiki/File:Ambulance_responding_sirens,_in_Poznan_%282019%29.webm),
  Wikimedia Commons, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
  The video previews are resized, muted and annotated. Keep attribution and credit
  those adaptations under CC BY-SA 4.0 if sharing.

## Why a separate ambulance score?

The stock Nano model with standard winning-class filtering missed both example
vehicles at the 0.25 display threshold. On inspected frames a generic Van label
often ranked higher. This version uses Medium and reads the ambulance channel
of the pinned YOLOv8 detector before selecting the winning class. It removes
overlapping duplicates at 0.5 IoU and displays the best class as context. It
never substitutes the van score for the ambulance score. The changed model and
post-processing are two simultaneous changes. A controlled comparison is still due.

To repeat the CPU diagnostic after CPU setup, run these from the project root:

    .\vision\.venv\cpu\Scripts\python.exe vision\detect.py --device cpu --excerpt
    .\vision\.venv\cpu\Scripts\python.exe vision\detect.py --device cpu --excerpt --clip poznan

Excerpt mode evaluates only source times 8000 through 9999 ms. It numbers processed
frames from zero. The clips were selected because an ambulance is visible. Reserve
different video and ordinary vans for independent evaluation.

## CPU development results included in evidence/

Nano with standard class filtering returned zero displayed boxes over 320 Edinburgh
and 402 Poznan frames. Medium with independent ambulance scoring was tested only
on seconds 8 to 10 in each clip. Edinburgh showed boxes in 25/60 frames, peak 0.680,
candidate start at 9405 ms. Poznan showed boxes in 24/60 frames, peak 0.457,
no candidate. This is a miss. These are two development examples, not an accuracy
estimate. The supplied runner uses Medium only. An empty result is never a grant.
