"""Fill a clip spec's "shots" keyframes from a face track (analysis JSON from analyze.py).

usage: python autoframe.py SPEC.json ANALYSIS.json [ANALYSIS2.json ...]
Each shot in the spec keeps its [start, end, wide_k] and the zoom of its first keyframe;
cx keyframes are rebuilt every 0.5 s from the largest face, median-smoothed over ±0.5 s
and eased, so the speaker stays centered when the camera drifts.
"""
import json
import statistics
import sys

spec_path, analyses = sys.argv[1], sys.argv[2:]
spec = json.load(open(spec_path))
samples = []
for p in analyses:
    samples += json.load(open(p))["samples"]
track = sorted((s["t"], max(s["faces"], key=lambda f: f["w"])["cx"]) for s in samples if s["faces"])


def cx_at(t, half=0.5):
    vals = [cx for ts, cx in track if abs(ts - t) <= half]
    return statistics.median(vals) if vals else None


shots = []
for a, b, k, kfs in spec["shots"]:
    zm = kfs[0][2]
    new, t, prev = [], a, kfs[0][1]
    while t < b - 1e-6:
        c = cx_at(t)
        prev = c if c is not None else prev
        new.append([round(t, 2), round(prev, 3), zm])
        t += 0.5
    c = cx_at(b - 0.1)
    new.append([round(b, 2), round(c if c is not None else prev, 3), zm])
    # light smoothing between neighbours to avoid jitter
    for i in range(1, len(new) - 1):
        new[i][1] = round((new[i - 1][1] + 2 * new[i][1] + new[i + 1][1]) / 4, 3)
    shots.append([a, b, k, new])
spec["shots"] = shots
json.dump(spec, open(spec_path, "w"), ensure_ascii=False, indent=1)
print("reframed", len(shots), "shots,", sum(len(s[3]) for s in shots), "keyframes")
