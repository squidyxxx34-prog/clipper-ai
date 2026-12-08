"""Detect shot cuts and faces in a source window (analysis at 960x540, 10 fps).

usage: analyze.py SRC START END OUT.json [YUNET_MODEL]
"""
import json
import subprocess
import sys

import cv2
import numpy as np

src, start, end, out = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
MODEL = sys.argv[5] if len(sys.argv) > 5 else "assets/models/yunet.onnx"
W, H, FPS = 960, 540, 10
proc = subprocess.Popen(
    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(start), "-i", src, "-t", str(end - start),
     "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
    stdout=subprocess.PIPE)
det = cv2.FaceDetectorYN.create(MODEL, "", (W, H), score_threshold=0.6)

samples, prev_hist, i = [], None, 0
while True:
    buf = proc.stdout.read(W * H * 3)
    if len(buf) < W * H * 3:
        break
    frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
    t = start + i / FPS
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    diff = 0.0 if prev_hist is None else float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
    prev_hist = hist
    _, faces = det.detect(frame)
    fl = []
    if faces is not None:
        for f in faces:
            x, y, w, h, score = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
            fl.append({"cx": (x + w / 2) / W, "cy": (y + h / 2) / H, "w": w / W, "score": round(score, 2)})
    samples.append({"t": round(t, 2), "cut": diff, "faces": fl})
    i += 1

cuts = [s["t"] for s in samples if s["cut"] > 0.45]
json.dump({"samples": samples, "cuts": cuts}, open(out, "w"))
print("samples", len(samples), "cuts", cuts)
