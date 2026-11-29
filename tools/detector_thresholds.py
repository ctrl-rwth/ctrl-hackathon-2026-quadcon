#!/usr/bin/env python3
"""What the team's ladder detector finds at its threshold 0.25, and what 0.20 and 0.15 would add.

    python tools/detector_thresholds.py --out out/detector_thresholds image1.jpg image2.jpg ...

The team's detector (ssp.visual_model.detect_ladders: Grounding DINO tiny, prompt "a ladder.",
text threshold 0.25) is run once per image with the box threshold at 0.15, and its boxes are
sorted into three bands: >= 0.25 (what the team's code keeps today), 0.20..0.25, 0.15..0.20.
Nothing is changed in the team's code and no threshold is lowered anywhere: this only reports.
Whether a box is a ladder or a false box is not decided here; boxes.csv and the annotated
sheets (green >= 0.25, yellow 0.20..0.25, red 0.15..0.20) are for a person to look at. Free.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BANDS = ((0.25, (0, 200, 0)), (0.20, (0, 220, 255)), (0.15, (0, 0, 255)))      # lower edge, BGR colour


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import cv2
    import numpy as np
    import torch
    from PIL import Image
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    from ssp.visual_model import MODEL_ID
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(MODEL_ID)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(device).eval()
    rows, tiles = [], []
    for k, path in enumerate(a.images):
        image = Image.open(path).convert("RGB")
        inputs = processor(images=image, text="a ladder.", return_tensors="pt").to(device)
        with torch.inference_mode():
            outputs = model(**inputs)
        res = processor.post_process_grounded_object_detection(outputs, inputs.input_ids, threshold=0.15, text_threshold=0.25,
                                                               target_sizes=[(image.height, image.width)])[0]
        bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
        t = max(2, round(max(bgr.shape[:2]) / 400))
        counts = [0, 0, 0]
        for box, score in sorted(zip(res["boxes"].tolist(), res["scores"].tolist()), key=lambda bs: bs[1]):
            band = next(i for i, (lo, _) in enumerate(BANDS) if score >= lo)
            counts[band] += 1
            x0, y0, x1, y1 = (int(v) for v in box)
            cv2.rectangle(bgr, (x0, y0), (x1, y1), BANDS[band][1], t)
            cv2.putText(bgr, f"{score:.2f}", (x0 + 4, y0 + 14 * t), cv2.FONT_HERSHEY_SIMPLEX, 0.45 * t, BANDS[band][1], t)
            rows.append([k + 1, path, round(score, 3), ">=0.25" if band == 0 else "0.20-0.25" if band == 1 else "0.15-0.20", x0, y0, x1, y1])
        s = 420 / bgr.shape[0]
        tile = cv2.resize(bgr, (int(bgr.shape[1] * s), 420))
        cv2.putText(tile, f"{k + 1}  {counts[0]}/{counts[1]}/{counts[2]}", (4, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 0, 255), 2)
        tiles.append(tile)
        print(f"{k + 1:2d} {Path(path).name[-40:]:40s} >=0.25: {counts[0]}   0.20-0.25: {counts[1]}   0.15-0.20: {counts[2]}", flush=True)
    with open(out / "boxes.csv", "w", newline="") as f:
        csv.writer(f).writerows([["n", "image", "score", "band", "x0", "y0", "x1", "y1"], *rows])
    row, sheets, width = [], [], 0
    for tile in tiles + [None]:
        if tile is None or width + tile.shape[1] > 2000:
            if row:
                strip = np.hstack(row)
                sheets.append(np.hstack([strip, np.full((420, 2000 - strip.shape[1], 3), 255, np.uint8)]))
            row, width = [], 0
        if tile is not None:
            row.append(tile)
            width += tile.shape[1]
    for i in range(0, len(sheets), 3):
        cv2.imwrite(str(out / f"sheet_{i // 3}.jpg"), np.vstack(sheets[i:i + 3]), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(f"device {device}; boxes.csv and {len(range(0, len(sheets), 3))} sheet(s) in {out}")


if __name__ == "__main__":
    main()
