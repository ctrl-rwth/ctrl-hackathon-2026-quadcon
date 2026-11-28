#!/usr/bin/env python3
"""One contact sheet per simulated site: every ladder with its ground truth, plus a top view.

    python tools/sim_gallery.py out/sim/gallery [default s1 s2 s3 s4 s5]

A person can check a generated site in a minute: is each ladder what its caption says?
Each tile is the colour camera's view from 2.0 m in front of the ladder (noise-free).
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate, truth  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

VERDICT_COLOUR = {"OK": (60, 150, 40), "PLEASE_CHECK": (0, 130, 220), "NOT_OK": (40, 40, 200)}


def view_pose(lad, distance: float) -> tuple[float, float, float]:
    """Camera pose in front of the ladder's labelled side, looking at the middle of it."""
    a = math.radians(lad.aisle_yaw_deg)
    cx, cy = lad.footprint()[0] if lad.lying else lad.xy
    return cx + distance * math.cos(a), cy + distance * math.sin(a), a + math.pi


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/sim/gallery")
    names = sys.argv[2:] or ["default", *generate.PRESET_SEEDS]
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        site = generate.get_site(name)
        robot = SimRobot(site=site, sensors=S.ideal(S.BAG), build_dir=out / "build" / name)
        rows = {r["ladder_id"]: r for r in truth.truth_rows(site)}
        tiles = []
        for lad in site.ladders:
            x, y, yaw = view_pose(lad, 2.0)
            robot.set_pose(x - robot.camera_offset * math.cos(yaw), y - robot.camera_offset * math.sin(yaw), yaw)
            img = cv2.resize(cv2.cvtColor(robot.capture().rgb, cv2.COLOR_RGB2BGR), (640, 360))
            row = rows[lad.ladder_id]
            cv2.rectangle(img, (0, 0), (640, 62), (255, 255, 255), -1)
            cv2.putText(img, f"{lad.ladder_id}  {row['kind']}  {lad.material}  {lad.length_m:.1f} m", (8, 22),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.62, (20, 20, 20), 2)
            cv2.putText(img, f"{lad.state} | label {lad.label_variant} at {lad.label_height}", (8, 46),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.52, (20, 20, 20), 1)
            cv2.putText(img, row["truth_verdict"], (470, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.58, VERDICT_COLOUR[row["truth_verdict"]], 2)
            tiles.append(img)
        robot.set_pose(*site.start_pose)
        top = cv2.resize(cv2.cvtColor(robot.overview(1600, 1000), cv2.COLOR_RGB2BGR), (640, 360))
        cv2.putText(top, f"{site.name}: {len(site.ladders)} ladders, {len(site.distractors)} distractors", (8, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        tiles.append(top)
        while len(tiles) % 4:
            tiles.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)])
        cv2.imwrite(str(out / f"site_{name}.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(out / f"site_{name}.jpg", f"{len(site.ladders)} ladders, {len(site.distractors)} distractors")
        robot.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
