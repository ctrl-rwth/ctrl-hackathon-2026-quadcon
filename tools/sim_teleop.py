#!/usr/bin/env python3
"""Drive the robot through the MuJoCo mock site with the keyboard.

    python tools/sim_teleop.py [--record out/sim/teleop]

Keys (click the 3D view first):
    UP / DOWN       faster forward / backward (steps of 0.1 m/s, max 1.0)
    LEFT / RIGHT    turn left / right (steps of 0.2 rad/s)
    , / .           sidestep left / right
    ENTER           stop
    ;               save one camera frame now (needs --record)

With --record the LiDAR (10 Hz), the IMU and a camera frame every 0.5 s are stored in the layout
of an extracted bag (sim/recorder.py). Sensor preset: SSP_SIM_SENSORS=bag|sheet.
The robot slides along walls and ladders instead of walking through them.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")          # camera frames are rendered off-screen
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mujoco  # noqa: E402
import mujoco.viewer  # noqa: E402

from sim.recorder import Recorder  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

DT = 0.05
KEY_RIGHT, KEY_LEFT, KEY_DOWN, KEY_UP, KEY_ENTER = 262, 263, 264, 265, 257
KEY_COMMA, KEY_PERIOD, KEY_SEMICOLON = 44, 46, 59


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", metavar="DIR", help="store camera frames and LiDAR scans here")
    ap.add_argument("--seconds", type=float, default=0.0, help="close by itself after this long (for tests)")
    a = ap.parse_args()

    robot = SimRobot()
    rec = Recorder(robot, Path(a.record)) if a.record else None
    cmd = {"v": 0.0, "w": 0.0, "lat": 0.0, "snap": False}
    clamp = lambda x, lim: max(-lim, min(lim, round(x, 2)))

    def on_key(key: int) -> None:
        if key == KEY_UP:
            cmd["v"] = clamp(cmd["v"] + 0.1, 1.0)
        elif key == KEY_DOWN:
            cmd["v"] = clamp(cmd["v"] - 0.1, 1.0)
        elif key == KEY_LEFT:
            cmd["w"] = clamp(cmd["w"] + 0.2, 1.2)
        elif key == KEY_RIGHT:
            cmd["w"] = clamp(cmd["w"] - 0.2, 1.2)
        elif key == KEY_COMMA:
            cmd["lat"] = clamp(cmd["lat"] + 0.1, 0.5)
        elif key == KEY_PERIOD:
            cmd["lat"] = clamp(cmd["lat"] - 0.1, 0.5)
        elif key == KEY_ENTER:
            cmd.update(v=0.0, w=0.0, lat=0.0)
        elif key == KEY_SEMICOLON:
            cmd["snap"] = True

    print(__doc__)
    tick, t_end = 0, time.monotonic() + a.seconds if a.seconds else None
    with mujoco.viewer.launch_passive(robot.model, robot.data, key_callback=on_key,
                                      show_left_ui=False, show_right_ui=False) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = robot.base_id
        viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = 4.5, -28, 150
        viewer.opt.geomgroup[3] = 0                      # hide the B2's collision boxes
        while viewer.is_running() and (t_end is None or time.monotonic() < t_end):
            t0 = time.perf_counter()
            with viewer.lock():
                robot.drive(cmd["v"], cmd["w"], DT, cmd["lat"])
            tick += 1
            if rec and (cmd["snap"] or tick % round(0.1 / DT) == 0):      # one LiDAR revolution = 0.1 s
                photo = cmd["snap"] or tick % round(0.5 / DT) == 0
                rec.tick("snapshot" if cmd["snap"] else "", camera=photo, lidar=tick % round(0.1 / DT) == 0)
                if photo:
                    print(f"t={robot.time:6.1f} s  pose=({robot.pose.x:.2f}, {robot.pose.y:.2f}, {robot.pose.yaw:+.2f})")
            cmd["snap"] = False
            viewer.sync()
            time.sleep(max(0.0, DT - (time.perf_counter() - t0)))
    if rec:
        rec.close()
    robot.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
