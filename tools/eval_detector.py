#!/usr/bin/env python3
"""Compare ladder detectors on labelled pictures, through the same call the pipeline uses.

    python tools/eval_detector.py data/ladder_mix/images/test_real yolov8m-oiv7.pt runs/ladder/mix/weights/best.pt

Labels are read from the matching labels/ folder ("<class> cx cy w h", fractions of the picture).
A box of the detector counts as a hit if it overlaps a labelled box with IoU >= 0.5; each
labelled box can be hit once, the most confident box first. Per weights file:

    AP50      area under the precision-recall curve over all confidences (1.0 = perfect)
    at a confidence threshold: labelled ladders found, missed, and false boxes

Fails to tell you: whether a "false box" is a real ladder that nobody labelled (Open Images
labels are not complete), and anything about pictures unlike the ones in the folder.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp.detector import YoloLadderDetector  # noqa: E402

IOU_MIN = 0.5


def iou(a: tuple, b: tuple) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def truth_boxes(image: Path, width: int, height: int) -> list[tuple]:
    label = Path(str(image).replace("/images/", "/labels/")).with_suffix(".txt")
    out = []
    for line in label.read_text(encoding="utf-8").splitlines() if label.is_file() else []:
        _, cx, cy, w, h = (float(v) for v in line.split()[:5])
        out.append(((cx - w / 2) * width, (cy - h / 2) * height, (cx + w / 2) * width, (cy + h / 2) * height))
    return out


def match(detections: list, truth: list[tuple]) -> list[tuple[float, bool]]:
    """(confidence, is a hit) per detection; the most confident detection chooses first."""
    free, out = list(range(len(truth))), []
    for d in sorted(detections, key=lambda d: -d.conf):
        best = max(free, key=lambda k: iou(d.box, truth[k]), default=None)
        hit = best is not None and iou(d.box, truth[best]) >= IOU_MIN
        if hit:
            free.remove(best)
        out.append((d.conf, hit))
    return out


def average_precision(scored: list[tuple[float, bool]], n_truth: int) -> float:
    """Area under precision(recall), precision made non-increasing from the right (the usual way)."""
    if not scored or not n_truth:
        return 0.0
    hits = np.array([h for _, h in sorted(scored, key=lambda s: -s[0])], float)
    tp, fp = np.cumsum(hits), np.cumsum(1 - hits)
    recall = np.concatenate([[0.0], tp / n_truth, [tp[-1] / n_truth]])
    precision = np.concatenate([[1.0], tp / (tp + fp), [0.0]])
    precision = np.maximum.accumulate(precision[::-1])[::-1]
    return float(np.sum(np.diff(recall) * precision[1:]))


def evaluate(folder: Path, weights: str, imgsz: int, thresholds: list[float]) -> dict:
    detector = YoloLadderDetector(weights, imgsz=imgsz, conf=0.01)
    scored, n_truth, n_images = [], 0, 0
    for image in sorted(folder.glob("*.jpg")):
        bgr = cv2.imread(str(image))
        if bgr is None:
            continue
        truth = truth_boxes(image, bgr.shape[1], bgr.shape[0])
        scored += match(detector.detect(bgr[:, :, ::-1]), truth)
        n_truth += len(truth)
        n_images += 1
    out = {"weights": weights, "pictures": n_images, "labelled_ladders": n_truth, "ap50": average_precision(scored, n_truth), "at": {}}
    for t in thresholds:
        found = sum(1 for c, h in scored if c >= t and h)
        out["at"][f"{t:.2f}"] = {"found": found, "missed": n_truth - found, "false_boxes": sum(1 for c, h in scored if c >= t and not h)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("weights", nargs="+")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, nargs="+", default=[0.15, 0.25, 0.5])
    ap.add_argument("--json")
    a = ap.parse_args()
    results = [evaluate(Path(a.folder).resolve(), w, a.imgsz, a.conf) for w in a.weights]
    print(f"{a.folder}: {results[0]['pictures']} pictures, {results[0]['labelled_ladders']} labelled ladders, imgsz {a.imgsz}")
    for r in results:
        cells = "  ".join(f"conf>={t}: found {v['found']}, missed {v['missed']}, false {v['false_boxes']}" for t, v in r["at"].items())
        print(f"  {r['weights']}: AP50 {r['ap50']:.3f}  {cells}")
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
