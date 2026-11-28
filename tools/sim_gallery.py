#!/usr/bin/env python3
"""One contact sheet per simulated site: every ladder with its ground truth, plus a top view.

    python tools/sim_gallery.py out/sim/gallery [default s1 s2 s3 s4 s5]
    python tools/sim_gallery.py out/sim/gallery hardset          (every hard-set site, sim/hardset.py)
    python tools/sim_gallery.py out/sim/gallery H05 H10

Hard-set sites get a tile for every ladder and for every thing that is not one (is_ladder=false).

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

from sim import generate, hardset, truth  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

VERDICT_COLOUR = {"OK": (60, 150, 40), "PLEASE_CHECK": (0, 130, 220), "NOT_OK": (40, 40, 200)}


def view_pose(lad, distance: float) -> tuple[float, float, float]:
    """Camera pose in front of the ladder's labelled side, looking at the middle of it."""
    a = math.radians(lad.aisle_yaw_deg)
    cx, cy = lad.footprint()[0] if lad.lying else lad.xy
    return cx + distance * math.cos(a), cy + distance * math.sin(a), a + math.pi


def caption(img, line1: str, line2: str, right: str, colour) -> None:
    cv2.rectangle(img, (0, 0), (640, 62), (255, 255, 255), -1)
    cv2.putText(img, line1, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (20, 20, 20), 2)
    cv2.putText(img, line2[:78], (8, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (20, 20, 20), 1)
    cv2.putText(img, right, (470, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.58, colour, 2)


def object_view(robot, site, o: dict) -> tuple[float, float, float]:
    """Body pose 2.2 m in front of an object: its front first, then the other directions in
    45 deg steps, the first one that is free and inside the site."""
    x0, y0, x1, y1 = site.bounds
    d = 2.2 + max(o["size"]) / 2
    for k in (0, 2, -2, 1, -1, 3, -3, 4):
        a = math.radians(o["yaw_deg"]) + k * math.pi / 4
        x, y, yaw = o["centre"][0] + d * math.cos(a), o["centre"][1] + d * math.sin(a), a + math.pi
        bx, by = x - robot.camera_offset * math.cos(yaw), y - robot.camera_offset * math.sin(yaw)
        if x0 + 0.5 < bx < x1 - 0.5 and y0 + 0.5 < by < y1 - 0.5 and not robot.collides(bx, by):
            return bx, by, yaw
    return bx, by, yaw


def get_site(name: str):
    if name.split()[0].upper() in hardset.NAMES:
        return hardset.get(name).site
    return generate.get_site(name)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/sim/gallery")
    names = sys.argv[2:] or ["default", *generate.PRESET_SEEDS]
    names = [n for name in names for n in (hardset.NAMES if name == "hardset" else [name])]
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        site = get_site(name)
        is_hard = name.split()[0].upper() in hardset.NAMES
        robot = SimRobot(site=site, sensors=S.ideal(S.BAG), build_dir=out / "build" / name)
        rows = {r["ladder_id"]: r for r in truth.truth_rows(site)}
        tiles = []
        for lad in site.ladders:
            x, y, yaw = view_pose(lad, 2.0)
            robot.set_pose(x - robot.camera_offset * math.cos(yaw), y - robot.camera_offset * math.sin(yaw), yaw)
            img = cv2.resize(cv2.cvtColor(robot.capture().rgb, cv2.COLOR_RGB2BGR), (640, 360))
            row = rows[lad.ladder_id]
            steps = f"  {lad.n_steps} steps" + (" x2" if lad.two_sided else "") if lad.n_steps else ""
            caption(img, f"{lad.ladder_id}  {row['kind']}{steps}  {lad.material}  {lad.length_m:.2f} m",
                    f"{lad.state} | label {lad.label_variant} at {lad.label_height}", row["truth_verdict"], VERDICT_COLOUR[row["truth_verdict"]])
            tiles.append(img)
        objects = [o for o in truth.object_rows(site) if o["class"] not in ("wall",)] if is_hard else []
        for o in objects:                                   # the hard set: everything that is not a ladder
            bx, by, yaw = object_view(robot, site, o)
            robot.set_pose(bx, by, yaw)
            img = cv2.resize(cv2.cvtColor(robot.capture().rgb, cv2.COLOR_RGB2BGR), (640, 360))
            caption(img, f"{o['name']}  {o['class']}", "not a ladder: no record may be made here", "is_ladder=false", (90, 90, 90))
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
