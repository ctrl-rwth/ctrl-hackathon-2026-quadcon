#!/usr/bin/env python3
"""Measure a ladder inside a box of one frame: leaning angle, base height, range.

    python tools/measure_boxes.py out/bag/<name> --frame 858 --box 630 0 940 715
    python tools/measure_boxes.py out/bag/<name> --detections out/bag/<name>/detect_640/detections.json

The folder is one written by tools/extract_frames.py or by the simulator. Boxes are x0 y0 x1 y1
in the colour image. With --detections every box of every frame in that file is measured.
Depth is registered to colour, "up" comes from the floor plane in the same frame.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import geometry as G  # noqa: E402
from ssp.dataset import Dataset  # noqa: E402
from ssp.floor import FloorTracker  # noqa: E402


def describe(m: G.SceneMeasurement) -> str:
    r = lambda x, n=2: "-" if x is None else f"{x:.{n}f}"
    angle = "-" if m.angle_deg is None else f"{m.angle_deg:.1f} +- {m.sigma_deg:.1f} deg"
    state = "valid" if m.valid else f"NOT VALID ({m.why_invalid})"
    return (f"{state} | angle {angle} | base {r(m.base_height_m)} m{' on a raised surface' if m.stands_on_slab else ''} | "
            f"range {r(m.range_m)} m | visible length {r(m.length_m)} m | top {r(m.top_height_m)} m | {m.n_points} points"
            + (f" | {'; '.join(m.notes)}" if m.notes else ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--frame", type=int)
    ap.add_argument("--box", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--detections", help="detections.json from tools/detect_ladders.py")
    ap.add_argument("--min-conf", type=float, default=0.3)
    ap.add_argument("--grow", type=float, default=0.2, help="widen each box by this fraction on every side")
    a = ap.parse_args()
    data = Dataset(a.folder)
    jobs: list[tuple[str, tuple, str]] = []
    if a.detections:
        for name, entry in json.loads(Path(a.detections).read_text()).items():
            for b in entry["boxes"]:
                if b["conf"] >= a.min_conf:
                    jobs.append((Path(name).stem, tuple(b["xyxy"]), f"conf {b['conf']:.2f}"))
    elif a.frame is not None and a.box:
        jobs.append((f"{a.frame:06d}", tuple(a.box), "given box"))
    else:
        ap.error("give --frame and --box, or --detections")
    floors, last = FloorTracker(), None
    for name, box, label in jobs:
        ref = data.frame(name)
        if last is None or last[0] != name:
            depth = data.depth_in_colour(ref)
            last = (name, depth, floors.update(depth, data.colour_k))
        _, depth, floor = last
        points = G.points_in_box(depth, box, data.colour_k, grow=a.grow)
        m = G.measure_scene(points, floor, core=G.in_box(points, box, data.colour_k),
                            sample_area=G.box_sample_area(depth.shape, box, data.colour_k, grow=a.grow))
        print(f"{name} box {[int(v) for v in box]} ({label}) floor {floor.camera_height_m:.3f} m"
              f"{' ASSUMED' if floor.assumed else ''}: {describe(m)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
