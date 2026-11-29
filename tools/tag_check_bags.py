#!/usr/bin/env python3
"""The DO NOT USE block check (ssp/tag_check.py) on every detector box of recorded walk-bys.

    python tools/tag_check_bags.py out/walkby/<run> [...] --out out/tag_bags

A walk-by logs each detector box (<run>/dino_boxes.csv) and names its extracted bag (<run>/run.json,
"folder"). For every box kept as a ladder the check runs on the UNPIXELATED colour frame inside that box,
exactly as the walk-by does for its full view. Writes <out>/<run>.json (per box: block or not) and one
sheet <out>/<run>_found.jpg with every box where a block was reported, for a person to look at: there is
no truth list for the bags, so "true" and "false" are what a person sees on that sheet.

Free: no model, no paid call. Fails when: a box holds red clothing next to something dark (the one false
alarm on the phone photos was a red jacket).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ssp import tag_check  # noqa: E402

TILE = 240          # px, side of one picture on the sheet


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out", default=str(ROOT / "out" / "tag_bags"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for run in map(Path, a.runs):
        folder = Path(json.loads((run / "run.json").read_text())["folder"])
        rows, tiles = [], []
        with open(run / "dino_boxes.csv") as f:
            for r in csv.DictReader(f):
                if r["fate"] != "ladder":
                    continue
                bgr = cv2.imread(str(folder / "colour" / f"{r['frame']}.png"))
                if bgr is None:
                    continue
                box = tuple(float(r[k]) for k in ("x0", "y0", "x1", "y1"))
                blocks = tag_check.find_blocks(bgr, ladder_box=box)
                rows.append({"frame": r["frame"], "box": [round(v) for v in box], "blocks": [{"box": list(map(int, b.box)), "face": b.face} for b in blocks]})
                if blocks:
                    x0, y0, x1, y1 = (int(v) for v in box)
                    for b in blocks:
                        cv2.rectangle(bgr, (int(b.box[0]), int(b.box[1])), (int(b.box[2]), int(b.box[3])), (0, 255, 0), 2)
                    crop = bgr[max(0, y0):y1, max(0, x0):x1]
                    s = TILE / max(crop.shape[:2])
                    crop = cv2.resize(crop, (max(1, int(crop.shape[1] * s)), max(1, int(crop.shape[0] * s))))
                    tile = np.full((TILE, TILE, 3), 255, np.uint8)
                    tile[:crop.shape[0], :crop.shape[1]] = crop
                    cv2.putText(tile, r["frame"], (4, TILE - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
                    tiles.append(tile)
        found = sum(1 for r in rows if r["blocks"])
        (out / f"{run.name}.json").write_text(json.dumps({"run": str(run), "boxes": len(rows), "boxes_with_a_block": found, "rows": rows}, indent=1))
        if tiles:
            per_row = 8
            tiles += [np.full((TILE, TILE, 3), 255, np.uint8)] * (-len(tiles) % per_row)
            cv2.imwrite(str(out / f"{run.name}_found.jpg"), np.vstack([np.hstack(tiles[k:k + per_row]) for k in range(0, len(tiles), per_row)]),
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        print(f"{run.name}: {len(rows)} ladder boxes, a block reported in {found}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
