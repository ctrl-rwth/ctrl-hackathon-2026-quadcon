#!/usr/bin/env python3
"""Replay a finished patrol in 3D: the kit's B2 walks the recorded path through the site again.

    DISPLAY=:2 python tools/patrol_replay3d.py out/patrol/<run> [--speed 4]

Reads only the run's files (run.json, scene3d/scene.json). No detector, no LiDAR: it fits in a
4 GB Docker where the live window does not. Shown in the window:
  - the robot on its recorded path (green dots behind it);
  - a small cube where each ladder picture was taken, when it was taken: blue all around the
    ladder (the 360 deg views), white close to the label;
  - a ball above each ladder once it has been looked at, coloured by its verdict at the end
    (green OK, orange PLEASE_CHECK, red NOT_OK).
Loops until the window is closed.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mujoco  # noqa: E402
import mujoco.viewer  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

VERDICT_RGBA = {"OK": (0.2, 0.75, 0.3, 1), "PLEASE_CHECK": (0.95, 0.6, 0.1, 1), "NOT_OK": (0.85, 0.15, 0.15, 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", help="output folder of a patrol (with run.json and scene3d/)")
    ap.add_argument("--speed", type=float, default=4.0, help="patrol seconds per real second")
    a = ap.parse_args()
    run = Path(a.run)
    scene = json.loads((run / "scene3d" / "scene.json").read_text())
    site_key = json.loads((run / "run.json").read_text()).get("site", "default")
    traj = np.array(scene["trajectory"], float)            # t, x, y, yaw
    ladders = scene["ladders"]
    views = [(v["t"], v["kind"], np.array(v["camera"]["T_world_camera"])[:3, 3])
             for l in ladders for v in l.get("views", []) if v["camera"]["T_world_camera"]]
    first_look = {i: min((v["t"] for v in l.get("views", [])), default=None) for i, l in enumerate(ladders)}

    robot = SimRobot(site=generate.get_site(site_key), build_dir=run / "replay_build")
    # No shadows or reflections: drawn by the CPU (no GPU in Docker) they cost 4x the time
    # (570 ms instead of 140 ms a frame) and the window freezes.
    robot.model.light_castshadow[:] = 0
    robot.model.mat_reflectance[:] = 0
    end_t = traj[-1, 0]

    def pose_at(t):
        k = int(np.searchsorted(traj[:, 0], t).clip(1, len(traj) - 1))
        (t0, x0, y0, a0), (t1, x1, y1, a1) = traj[k - 1], traj[k]
        f = 0.0 if t1 == t0 else min(1.0, max(0.0, (t - t0) / (t1 - t0)))
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        return x0 + f * (x1 - x0), y0 + f * (y1 - y0), a0 + f * da, math.hypot(x1 - x0, y1 - y0) > 0.02

    def draw(scn, t):
        scn.ngeom = 0

        def geom(kind, size, pos, rgba):
            if scn.ngeom < scn.maxgeom:
                mujoco.mjv_initGeom(scn.geoms[scn.ngeom], kind, np.array(size, float), np.array(pos, float),
                                    np.eye(3).ravel(), np.array(rgba, np.float32))
                scn.ngeom += 1

        for tt, x, y, _ in traj[traj[:, 0] <= t][::2]:
            geom(mujoco.mjtGeom.mjGEOM_SPHERE, (0.04, 0, 0), (x, y, 0.03), (0.2, 0.8, 0.3, 0.8))
        for tt, kind, pos in views:
            if tt <= t:
                rgba = (1, 1, 1, 1) if kind == "label_close_up" else (0.15, 0.5, 0.95, 1)
                geom(mujoco.mjtGeom.mjGEOM_BOX, (0.06, 0.06, 0.06), pos, rgba)
        for i, l in enumerate(ladders):
            if first_look[i] is not None and first_look[i] <= t:
                rgba = VERDICT_RGBA.get(l.get("verdict"), (0.2, 0.45, 0.95, 1))
                geom(mujoco.mjtGeom.mjGEOM_SPHERE, (0.15, 0, 0), (*l["position"], 2.4), rgba)

    view = mujoco.MjData(robot.model)
    with mujoco.viewer.launch_passive(robot.model, view, show_left_ui=False, show_right_ui=False) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = robot.base_id
        viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = 7.0, -50, -90
        start = time.monotonic()
        while viewer.is_running():
            t = ((time.monotonic() - start) * a.speed) % (end_t + 10.0)
            x, y, yaw, moving = pose_at(min(t, end_t))
            robot._phase += 0.6 if moving else 0.0
            robot.set_pose(x, y, yaw, stepping=1.0 if moving else 0.0)
            looked = sum(1 for i in first_look if first_look[i] is not None and first_look[i] <= t)
            n_views = sum(1 for v in views if v[0] <= t)
            text = (f"REPLAY x{a.speed:g}   t = {min(t, end_t):5.0f} / {end_t:.0f} s\n"
                    f"ladders looked at {looked} / {len(ladders)}, pictures taken {n_views}")
            if t >= end_t:
                text += "\n" + "\n".join(f"{l['id']}: {l.get('verdict') or l['status']}" for l in ladders)
            with viewer.lock():
                view.qpos[:] = robot.data.qpos
                mujoco.mj_forward(robot.model, view)
                draw(viewer.user_scn, t)
            # Outside the lock: set_texts takes the viewer's lock itself (inside, it deadlocks).
            viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150, mujoco.mjtGridPos.mjGRID_TOPLEFT, text, ""))
            viewer.sync()
            time.sleep(0.05)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
