#!/usr/bin/env python3
"""Contact sheets of detector boxes, so a person can count found / missed / false quickly.

    python tools/detection_sheets.py out/bag/<name> out/bag/<name>/look/detect \\
        --detections 640=out/bag/<name>/detect_640/detections.json 1280=out/bag/<name>/detect_1280/detections.json \\
        --frames 228:427:18 702:901:18

Each sheet shows 12 frames. Boxes of the first detections file are yellow, of the second magenta,
each with its confidence.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLOURS = [(0, 255, 255), (255, 0, 255), (0, 255, 0)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("out_prefix")
    ap.add_argument("--detections", nargs="+", required=True, metavar="LABEL=FILE")
    ap.add_argument("--frames", nargs="+", required=True, help="frame numbers or start:stop:step ranges; one sheet per argument")
    a = ap.parse_args()
    dets = [(lab, json.loads(Path(path).read_text())) for lab, path in (d.split("=", 1) for d in a.detections)]
    root = Path(a.folder)
    Path(a.out_prefix).parent.mkdir(parents=True, exist_ok=True)
    for k, spec in enumerate(a.frames):
        frames = list(range(*map(int, spec.split(":")))) if ":" in spec else [int(v) for v in spec.split(",")]
        tiles, counts = [], {lab: [] for lab, _ in dets}
        for f in frames[:12]:
            name = f"{f:06d}.png"
            img = cv2.imread(str(root / "colour" / name))
            if img is None:
                continue
            for j, (lab, d) in enumerate(dets):
                boxes = d.get(name, {}).get("boxes", [])
                counts[lab].append(len(boxes))
                for b in boxes:
                    x0, y0, x1, y1 = b["xyxy"]
                    o = 4 * j
                    cv2.rectangle(img, (x0 + o, y0 + o), (x1 - o, y1 - o), COLOURS[j % 3], 4)
                    cv2.putText(img, f"{b['conf']:.2f}", (x0 + 6, y0 + 34 if j == 0 else y1 - 12),
                                cv2.FONT_HERSHEY_SIMPLEX, 1.0, COLOURS[j % 3], 3)
            img = cv2.resize(img, (640, 360))
            cv2.putText(img, str(f), (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
            tiles.append(img)
        while len(tiles) % 3:
            tiles.append(np.zeros_like(tiles[0]))
        out = f"{a.out_prefix}_{k + 1}.jpg"
        cv2.imwrite(out, np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)]), [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(out, "frames", frames[:12], "boxes per frame", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
