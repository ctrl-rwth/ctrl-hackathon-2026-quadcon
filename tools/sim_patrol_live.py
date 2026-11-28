#!/usr/bin/env python3
"""Watch the whole patrol live: survey, every ladder inspected all around, report. With the motion guard.

    DISPLAY=:2 python tools/sim_patrol_live.py --site default --out out/patrol/live
    options: --headless (no window), --fast (no real-time pacing), --views 8, --site s1..s5,
             and any option of tools/run_patrol.py after them (--weights, --seed, --telegram ...)

This IS tools/run_patrol.py --source sim (Oguz's mission; the team's detector, tracker and
geometry; the stand-in label reader and item inspector; Paul's Java protocol for the verdicts,
the CSV and the PDFs; the evaluation against ground truth), with three additions set from here,
without changing anything in sim/ or ssp/:

  1. Every walking command goes through the motion guard (ros2_ws/src/motion_guard), fed with the
     simulated LiDAR. Two profiles: PATROL while travelling (stop 0.45 m, 0.6 m/s) and INSPECT
     while working at a ladder (stop 0.20 m, 0.25 m/s), so the camera can get close to the label.
  2. Each ladder is looked at from up to --views directions all around it (every 45 deg with 8),
     where there is room, instead of only from where it was first seen.
  3. A MuJoCo window shows it as it happens: phase, ladder, guard state, LiDAR, guard zones,
     ladders found (orange), inspected (blue), then their verdicts (green / orange / red).

At the end: the same files as run_patrol.py in --out, plus guard_report.json.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")      # camera images are rendered off-screen
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "motion_guard"))

import mujoco  # noqa: E402
import numpy as np  # noqa: E402

import run_patrol  # noqa: E402  the team's pipeline, used as it is
from motion_guard.cloud_utils import side_distances  # noqa: E402
from motion_guard.guard_core import GuardConfig, Inputs, MotionGuard, Velocity, tilt_from_quaternion  # noqa: E402
from sim import adapters, mission, nav  # noqa: E402
import sim.robot  # noqa: E402
from sim.robot import wrap_angle  # noqa: E402
from ssp.tracker import Track  # noqa: E402

# Two guard profiles. INSPECT is close and slow: the camera must get to ~0.40 m of a label.
PATROL = GuardConfig()
INSPECT = GuardConfig(max_vx=0.25, max_vy=0.15, max_wz=0.6, stop_distance=0.20, slow_distance=0.60,
                      approach_speed=0.08)
BODY = dict(half_length=0.60, half_width=0.25, z_min=-0.45, z_max=0.40, margin=0.15, ignore=2)
VERDICT_RGBA = {"OK": (0.2, 0.75, 0.3, 1), "PLEASE_CHECK": (0.95, 0.6, 0.1, 1), "NOT_OK": (0.85, 0.15, 0.15, 1)}

# What the window shows, written by the patrol thread, read by the window.
LIVE = {"robot": None, "patrol": None, "phase": "starting", "inspecting": False, "decision": None,
        "points": np.empty((0, 3)), "goal": None, "survey_n": 0, "survey_i": 0, "views": 0,
        "ladder": None, "inspected": [], "verdicts": [], "done": False, "realtime": True, "nav": "b2",
        "guard": {"stops": {}, "min_front_m": None, "contacts": 0, "inspect_seconds": 0.0, "patrol_seconds": 0.0}}


def scan_in_body_frame(robot) -> np.ndarray:
    """One LiDAR revolution of the simulated sensor, moved into the body frame."""
    s = robot.lidar_scan()
    world = s["origin_world"] + s["xyz"] @ s["R_world_lidar"].T
    base = robot.data.xpos[robot.base_id]
    R = robot.data.xmat[robot.base_id].reshape(3, 3)
    return (world - base) @ R


# ---------------------------------------------------------------- hook 1: the guard
class GuardedSimBase(adapters.SimBase):
    """SimBase with the motion guard between the mission's commands and the robot."""

    def __init__(self, robot, limits=None):
        super().__init__(robot, limits)
        self.guard = MotionGuard(PATROL)
        self.inputs = Inputs(now=0.0)
        self.last_level = None

    def step(self, dt: float = 0.1) -> bool:
        t0 = time.perf_counter()
        r, g = self.robot, LIVE["guard"]
        vx, vy, wz = self.watchdog.command()
        points = scan_in_body_frame(r)
        dist = side_distances(points, BODY["half_length"], BODY["half_width"], BODY["z_min"],
                              BODY["z_max"], BODY["margin"], BODY["ignore"])
        t = r.time
        i = self.inputs
        i.now, i.cmd, i.cmd_time, i.distances, i.cloud_time = t, Velocity(vx, vy, wz), t, dist, t
        w, x, y, z = r.data.xquat[r.base_id]
        i.tilt_deg, i.state_time = tilt_from_quaternion(w, x, y, z), t
        self.guard.config = INSPECT if LIVE["inspecting"] else PATROL
        d = self.guard.step(i)

        # bookkeeping for the window and guard_report.json
        g["inspect_seconds" if LIVE["inspecting"] else "patrol_seconds"] += dt
        if d.level == "STOP" and self.last_level != "STOP" and d.reasons:
            kind = d.reasons[0].split()[0]
            g["stops"][kind] = g["stops"].get(kind, 0) + 1
        if d.level == "STOP" and any(r.startswith("OBSTACLE") for r in d.reasons):
            LIVE["obstacle_stop_t"] = t
        self.last_level = d.level
        if vx > 0 and not math.isinf(dist.front):
            g["min_front_m"] = round(min(g["min_front_m"] or 9.0, dist.front), 3)
        band = points[(points[:, 2] > BODY["z_min"]) & (points[:, 2] < BODY["z_max"])
                      & (np.abs(points[:, 0]) < 3.0) & (np.abs(points[:, 1]) < 3.0)]
        LIVE["points"] = np.unique(np.round(band / 0.1), axis=0) * 0.1
        LIVE["decision"] = d
        record_trace(r, t, d)
        self.ticks = getattr(self, "ticks", 0) + 1
        if self.ticks % 5 == 0:                  # 2 scans per simulated second into the 3D map
            record_map(r, points)

        out = d.cmd
        if out.is_zero():
            r.move_to(r.pose.x, r.pose.y, r.pose.yaw, dt, check=False)
            ok = True
        else:
            ok = r.drive(out.x, out.wz, dt, lateral=out.y)
            g["contacts"] += 0 if ok else 1
        if LIVE["realtime"]:
            time.sleep(max(0.0, dt - (time.perf_counter() - t0)))
        return ok


mission.SimBase = GuardedSimBase


# ---------------------------------------------------------------- 3D output for the web page
# out/scene3d/map_points.ply  every LiDAR point seen so far, map frame, one per 5 cm cube
# out/scene3d/scene.json      robot, path, ladders (found / inspected / verdict), guard; see docs/SCENE3D.md
# Rewritten every 10 s of patrol (atomically), so a web page can poll them while the robot works.
VOXEL_M = 0.05
SCENE_EVERY_S = 10.0
MAP = {"acc": np.empty((0, 3), np.int32), "new": []}


def record_map(robot, points_body: np.ndarray) -> None:
    base = robot.data.xpos[robot.base_id]
    R = robot.data.xmat[robot.base_id].reshape(3, 3)
    world = base + points_body @ R.T
    MAP["new"].append(np.unique(np.floor(world / VOXEL_M).astype(np.int32), axis=0))
    if len(MAP["new"]) >= 20:
        _compact_map()


def _compact_map() -> None:
    if MAP["new"]:
        MAP["acc"] = np.unique(np.concatenate([MAP["acc"], *MAP["new"]]), axis=0)
        MAP["new"] = []


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_scene3d(out: Path, done: bool = False) -> None:
    folder = out / "scene3d"
    folder.mkdir(parents=True, exist_ok=True)
    _compact_map()
    pts = ((MAP["acc"] + 0.5) * VOXEL_M).astype("<f4")
    header = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(pts)}\n"
              "property float x\nproperty float y\nproperty float z\nend_header\n").encode()
    _write_atomic(folder / "map_points.ply", header + pts.tobytes())
    tr = LIVE.get("trace") or []
    robot = LIVE["robot"]
    pose = tr[-1] if tr else None
    def views_of(p):
        return [v for v in VIEWS if v["ladder_at"] and math.dist(v["ladder_at"], p) < 0.5]

    if done and LIVE["verdicts"]:
        ladders = [{"id": lid, "position": [round(p[0], 2), round(p[1], 2)], "status": "decided",
                    "verdict": v, "record": f"../ladder_{lid}.json", "views": views_of(p)}
                   for p, v, lid in LIVE["verdicts"]]
    else:
        found = pose["found"] if pose else []
        ladders = [{"id": f"track-{k + 1}", "position": [round(p[0], 2), round(p[1], 2)],
                    "status": "inspected" if any(math.dist(p, q) < 0.3 for q in LIVE["inspected"]) else "found",
                    "verdict": None, "views": views_of(p)} for k, p in enumerate(found)]
    scene = {
        "schema": "quadcon-scene3d/1",
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "done": done,
        "site": getattr(robot.site, "name", "") if robot else "",
        "frame": "map: x, y on the floor, z up, metres; yaw in rad, counter-clockwise from +x",
        "map_points": {"file": "map_points.ply", "voxel_m": VOXEL_M, "count": int(len(pts))},
        "robot": None if pose is None else {
            "t": round(pose["t"], 1), "pose": [round(pose["x"], 3), round(pose["y"], 3), round(pose["yaw"], 3)],
            "size_m": [1.10, 0.45, 0.65], "guard_level": pose["level"], "phase": pose["phase"],
            "goal": pose["goal"] and [round(pose["goal"][0], 2), round(pose["goal"][1], 2)]},
        "trajectory": [[round(s["t"], 1), round(s["x"], 2), round(s["y"], 2), round(s["yaw"], 2)] for s in tr[::3]],
        "ladders": ladders,
        "guard": LIVE["guard"],
        "report": {"csv": "../protocol.csv", "pdf_folder": "../pdf/", "results": "../results.json"} if done else None,
    }
    _write_atomic(folder / "scene.json", json.dumps(scene, indent=1).encode())


# ---------------------------------------------------------------- replay video (top view)
TRACE_EVERY_S = 0.3


def record_trace(robot, t, decision):
    """Every 0.3 s of simulated time: what the replay video needs. Cheap: no drawing here."""
    tr = LIVE.setdefault("trace", [])
    if tr and t - tr[-1]["t"] < TRACE_EVERY_S - 1e-6:
        return
    p = robot.pose
    c, s = math.cos(p.yaw), math.sin(p.yaw)
    pts = LIVE["points"]
    pts = pts[::max(1, len(pts) // 250)]          # an even sample, not just the first rows
    cells = [(p.x + c * bx - s * by, p.y + s * bx + c * by) for bx, by, _ in pts]
    patrol = LIVE["patrol"]
    tr.append({"t": t, "x": p.x, "y": p.y, "yaw": p.yaw, "level": decision.level, "phase": LIVE["phase"],
               "insp": LIVE["inspecting"], "goal": LIVE["goal"], "cells": cells,
               "found": [tuple(k.position) for k in patrol.tracks()] if patrol else [],
               "inspected": list(LIVE["inspected"])})
    if LIVE.get("out") and t - LIVE.get("scene_t", -1e9) >= SCENE_EVERY_S:
        LIVE["scene_t"] = t
        write_scene3d(LIVE["out"])


def write_video(out: Path) -> None:
    """patrol_replay.mp4: the whole patrol from above, 0.3 s of patrol per frame at 20 frames/s."""
    import cv2
    ov, tr = LIVE.get("overview"), LIVE.get("trace") or []
    if ov is None or not tr:
        return
    img, campos, fovy = ov
    base = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    h, w = base.shape[:2]
    f = (h / 2) / math.tan(math.radians(fovy) / 2)
    px = lambda x, y: (int(w / 2 + f * (x - campos[0]) / campos[2]), int(h / 2 - f * (y - campos[1]) / campos[2]))
    level_bgr = {"OK": (60, 170, 40), "SLOW": (0, 170, 240), "STOP": (40, 40, 220), "IDLE": (160, 160, 160)}
    verdict_bgr = {"OK": (60, 170, 40), "PLEASE_CHECK": (0, 150, 240), "NOT_OK": (40, 40, 220)}
    size = (1280, int(1280 * h / w))
    vw = cv2.VideoWriter(str(out / "patrol_replay.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 20, size)

    def body_poly(s, x0, x1, y0, y1):
        c, sn = math.cos(s["yaw"]), math.sin(s["yaw"])
        return np.array([px(s["x"] + c * bx - sn * by, s["y"] + sn * bx + c * by)
                         for bx, by in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], np.int32)

    def frame_at(i, verdicts=None):
        s = tr[i]
        fr = base.copy()
        pts = np.array([px(q["x"], q["y"]) for q in tr[:i + 1]], np.int32)
        cv2.polylines(fr, [pts], False, (90, 200, 90), 2, cv2.LINE_AA)
        for wx, wy in s["cells"]:
            cv2.circle(fr, px(wx, wy), 2, (240, 160, 40), -1)
        cfg = INSPECT if s["insp"] else PATROL
        edge = BODY["half_length"]
        overlay = fr.copy()
        cv2.fillPoly(overlay, [body_poly(s, edge + cfg.stop_distance, edge + cfg.slow_distance, -0.4, 0.4)], (0, 200, 255))
        cv2.fillPoly(overlay, [body_poly(s, edge, edge + cfg.stop_distance, -0.4, 0.4)], (40, 40, 230))
        fr = cv2.addWeighted(overlay, 0.35, fr, 0.65, 0)
        cv2.fillPoly(fr, [body_poly(s, -0.55, 0.55, -0.225, 0.225)], (245, 245, 245))
        cv2.polylines(fr, [body_poly(s, -0.55, 0.55, -0.225, 0.225)], True, level_bgr.get(s["level"], (200, 200, 200)), 3)
        if s["goal"]:
            cv2.drawMarker(fr, px(*s["goal"]), (90, 220, 90), cv2.MARKER_DIAMOND, 18, 2)
        for pos in s["found"]:
            done = any(math.dist(pos, q) < 0.3 for q in s["inspected"])
            cv2.circle(fr, px(*pos), 16, (230, 120, 40) if done else (0, 200, 255), 3)
        for pos, v, lid in verdicts or []:
            cv2.circle(fr, px(*pos), 20, verdict_bgr.get(v, (200, 200, 200)), 5)
            cv2.putText(fr, f"{lid[-6:]} {v}", (px(*pos)[0] + 24, px(*pos)[1] + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        lines = [f"t = {s['t']:5.0f} s   guard {s['level']}" + ("   INSPECT profile" if s["insp"] else ""),
                 s["phase"][:80], f"ladders found {len(s['found'])}, inspected {len(s['inspected'])}"]
        if verdicts:
            lines = ["Patrol done. Verdicts (Java protocol):"] + [f"  {lid}: {v}" for _, v, lid in verdicts]
        y = 40
        for line in lines:
            cv2.putText(fr, line, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 5, cv2.LINE_AA)
            cv2.putText(fr, line, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
            y += 36
        return cv2.resize(fr, size)

    for i in range(len(tr)):
        vw.write(frame_at(i))
    last = frame_at(len(tr) - 1, LIVE["verdicts"])
    for _ in range(20 * 5):                      # hold the result for 5 s
        vw.write(last)
    vw.release()


# ---------------------------------------------------------------- hook 2: all round
_seen_directions = Track.view_directions


def all_round(self, sector_deg: float = 45.0, limit: int = 3) -> list[float]:
    """N directions all around the ladder, starting from its front (or where it was seen)."""
    base = self.facing()
    if base is None:
        seen = _seen_directions(self, sector_deg, limit)
        base = seen[0] if seen else 0.0
    n = LIVE["views_wanted"]
    return [base + k * 2.0 * math.pi / n for k in range(n)]


Track.view_directions = all_round


# ---------------------------------------------------------------- hook 3: what to show
class LiveSimRobot(sim.robot.SimRobot):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        LIVE["robot"] = self
        try:                                     # background of the replay video
            cam = self.model.camera("overview")
            home = (self.pose.x, self.pose.y, self.pose.yaw)
            self.set_pose(-50.0, -50.0, 0.0)      # out of the picture: the video draws the robot itself
            LIVE["overview"] = (self.overview(1600, 1000), tuple(cam.pos), float(cam.fovy[0]))
            self.set_pose(*home)
        except Exception as e:                   # no video then, the patrol still runs
            print(f"no overview picture for the replay video: {e}")
            LIVE["overview"] = None


class LivePatrol(run_patrol.Patrol):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        LIVE["patrol"] = self


sim.robot.SimRobot = LiveSimRobot
run_patrol.Patrol = LivePatrol

_survey_points, _inspect, _go_to = mission.survey_points, mission._inspect, mission.Navigator.go_to
_run, _sim_source, _navigator_init = mission.run, mission.SimSource, mission.Navigator.__init__
_decide_and_write = run_patrol.decide_and_write
# What mission.run works with, caught on the way in, so a ladder can be inspected as soon as it
# is found (--order as-found) with Oguz's own _inspect.
CTX = {"done_ids": set(), "stats": {"labels_located": 0, "labels_read": 0, "no_viewpoint": 0},
       "state": {"observe": True, "frames": 0, "tick": 0}}


def run_hook(robot, patrol, reader, inspector, cfg=None, *a, **k):
    CTX.update(reader=reader, inspector=inspector, cfg=cfg or mission.MissionConfig())
    stats = _run(robot, patrol, reader, inspector, CTX["cfg"], *a, **k)
    for key, n in CTX["stats"].items():       # ladders inspected during the survey count too
        stats[key] = stats.get(key, 0) + n
    stats["frames"] = stats.get("frames", 0) + CTX["state"]["frames"]
    stats["ladders_inspected"] = len(CTX["done_ids"])
    return stats


def sim_source_hook(robot):
    source = _sim_source(robot)
    grab = source.grab

    def grab_and_keep():
        obs = grab()
        if LIVE["inspecting"] and LIVE.get("out") is not None:
            save_view(obs)                     # every deliberate view of a ladder, for perception
        return obs

    source.grab = grab_and_keep
    CTX["source"] = source
    return source


VIEWS: list[dict] = []
CLOSE_UP_M = 1.0   # camera closer than this to the ladder: a label close-up, else a view from around it


def save_view(obs) -> None:
    """scene3d/views/view_NNNN.jpg (colour), .png (depth, uint16 mm, 0 = none) and the camera pose.
    T_world_camera is the 4x4 pose of the colour camera's optical frame (x right, y down, z ahead)
    in the map frame; K = fx, fy, cx, cy in pixels. Enough to put each pixel into the 3D map."""
    import cv2
    folder = LIVE["out"] / "scene3d" / "views"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"view_{len(VIEWS) + 1:04d}"
    cv2.imwrite(str(folder / f"{name}.jpg"), cv2.cvtColor(obs.colour, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
    if obs.depth is not None:
        cv2.imwrite(str(folder / f"{name}.png"), np.clip(obs.depth * 1000.0, 0, 65535).astype(np.uint16))
    T = (obs.truth or {}).get("colour_T_world")
    ladder = LIVE["ladder"]
    cam_xy = None if T is None else (float(T[0, 3]), float(T[1, 3]))
    near = cam_xy is not None and ladder is not None and math.dist(cam_xy, ladder) < CLOSE_UP_M
    h, w = obs.colour.shape[:2]
    VIEWS.append({
        "image": f"views/{name}.jpg", "depth": f"views/{name}.png" if obs.depth is not None else None,
        "t": round(float(obs.stamp), 2), "kind": "label_close_up" if near else "around",
        "ladder_at": None if ladder is None else [round(ladder[0], 2), round(ladder[1], 2)],
        "camera": {"T_world_camera": None if T is None else np.round(T, 5).tolist(),
                   "K": [round(float(v), 3) for v in obs.colour_k], "size": [w, h],
                   "optical_frame": "x right, y down, z ahead"}})


def navigator_init_hook(self, robot, base, grid, cfg, on_tick):
    _navigator_init(self, robot, base, grid, cfg, on_tick)
    CTX["navi"] = self
    # mission.run's own state (its "observe" switch) lives in on_tick's closure. Inspecting with
    # it, as mission.run does, stops the once-a-second detector frames while at a ladder.
    for cell in on_tick.__closure__ or ():
        v = cell.cell_contents
        if isinstance(v, dict) and "observe" in v and "frames" in v:
            CTX["run_state"] = v


def survey_points_hook(grid, start, spacing):
    if LIVE.get("nav") == "b2":
        pts = b2_survey_points(grid, start, spacing)
    else:
        pts = _survey_points(grid, start, spacing)
    LIVE["survey_n"] = len(pts)
    return pts


def inspect_hook(track, *a, **k):
    if track.track_id in CTX["done_ids"]:
        return None                            # already inspected as soon as it was found
    CTX["done_ids"].add(track.track_id)
    LIVE.update(inspecting=True, ladder=tuple(track.position), views=0)
    n = len(LIVE["inspected"]) + 1
    LIVE["phase"] = f"Ladder {n}: looking at it from all sides, then the label close up"
    try:
        return _inspect(track, *a, **k)
    finally:
        LIVE["inspecting"] = False
        LIVE["inspected"].append(tuple(track.position))
        LIVE["ladder"] = None


def inspect_found_ladders():
    """--order as-found: before walking on, inspect every confirmed ladder not inspected yet."""
    navi, patrol = CTX.get("navi"), LIVE["patrol"]
    if navi is None or patrol is None or "source" not in CTX:
        return
    here = (navi.robot.pose.x, navi.robot.pose.y)
    for track in sorted(patrol.tracks(), key=lambda t: math.dist(t.position, here)):
        if track.track_id not in CTX["done_ids"]:
            mission._inspect(track, navi.robot, patrol, navi, CTX["source"], CTX["reader"], CTX["inspector"],
                             CTX["cfg"], CTX.get("run_state", CTX["state"]), CTX["stats"])


def go_to_hook(self, x, y, yaw=None):
    if LIVE["inspecting"]:
        LIVE["views"] += 1
    elif LIVE["survey_i"] < LIVE["survey_n"]:
        if LIVE["order"] == "as-found":
            inspect_found_ladders()            # a ladder was found at the last stop: inspect it now
        LIVE["survey_i"] += 1
        LIVE["phase"] = f"Survey point {LIVE['survey_i']}/{LIVE['survey_n']}: walk there, look around"
    else:
        LIVE["phase"] = "Last ladders, then back to the start"
    LIVE["goal"] = (x, y)
    if hasattr(self, "navigate"):              # B2Navigator
        return self.navigate(x, y, yaw)
    return _go_to(self, x, y, yaw)


_straight_to = mission.Navigator.straight_to
CLOSE_ENOUGH_M = 0.45   # = the guard's stop distance in PATROL


def straight_to_hook(self, x, y, yaw=None):
    """The planner keeps 0.5 m from obstacles (a 0.42 m circle); the guard keeps the 1.2 m long
    body 0.45 m away. So a waypoint near a wall can be inside the guard's stop zone. If the guard
    stopped the robot for an obstacle less than CLOSE_ENOUGH_M short of it, it counts as reached:
    nobody can get closer safely, and from there the robot can still look around."""
    g = LIVE["guard"]
    for attempt in range(2):
        started = self.robot.time
        if _straight_to(self, x, y, yaw):
            return True
        short = math.hypot(x - self.robot.pose.x, y - self.robot.pose.y)
        if short <= CLOSE_ENOUGH_M and LIVE.get("obstacle_stop_t", -1.0) >= started:
            g["waypoints_reached_short"] = g.get("waypoints_reached_short", 0) + 1
            return True
        if attempt == 0:
            # Recovery, as ROS 2 navigation does: back off 0.3 m (the guard checks behind), retry once.
            g["backups"] = g.get("backups", 0) + 1
            for _ in range(15):
                self.base.move(-0.2, 0.0, 0.0)
                self._tick()
            self.base.stop()
    return False


# ---------------------------------------------------------------- hook 4: navigation for the B2's size
TURN_CLEARANCE_M = 0.95   # centre to obstacle where the 1.2 m body can turn on the spot with room
GOAL_TOLERANCE_M = 0.25
LOOKAHEAD_M = 0.6


def clearance_field(site, grid) -> np.ndarray:
    """Distance (m) from every grid cell centre to the nearest obstacle footprint or site edge."""
    nx, ny = grid.shape
    xs = grid.origin[0] + (np.arange(nx) + 0.5) * nav.CELL
    ys = grid.origin[1] + (np.arange(ny) + 0.5) * nav.CELL
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    x0, y0, x1, y1 = site.bounds
    d = np.minimum.reduce([X - x0, x1 - X, Y - y0, y1 - Y])
    for (cx, cy), (sx, sy), yaw in site.footprints():
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        lx, ly = c * (X - cx) + s * (Y - cy), -s * (X - cx) + c * (Y - cy)
        d = np.minimum(d, np.hypot(np.maximum(np.abs(lx) - sx / 2, 0), np.maximum(np.abs(ly) - sy / 2, 0)))
    return d


def b2_survey_points(grid, start, spacing):
    """Like Oguz's survey points, but each one where the B2 has room to turn round on the spot."""
    clear = clearance_field(LIVE["robot"].site, grid)
    nx, ny = grid.shape
    step = max(1, int(round(spacing / nav.CELL)))
    reach = int(round(1.2 / nav.CELL))          # look for a roomy cell within 1.2 m
    pts = []
    for i in range(step // 2, nx, step):
        for j in range(step // 2, ny, step):
            a0, a1, b0, b1 = max(0, i - reach), min(nx, i + reach + 1), max(0, j - reach), min(ny, j + reach + 1)
            window = clear[a0:a1, b0:b1]
            if window.max() < TURN_CLEARANCE_M:
                continue                         # no room to look round here
            ok = np.argwhere(window >= TURN_CLEARANCE_M)
            k = min(ok, key=lambda c: (c[0] + a0 - i) ** 2 + (c[1] + b0 - j) ** 2)
            pts.append(grid.xy(int(k[0] + a0), int(k[1] + b0)))
    order, here = [], start
    while pts:
        nxt = min(pts, key=lambda p: math.dist(p, here))
        pts.remove(nxt)
        order.append(nxt)
        here = nxt
    return order


class B2Navigator(mission.Navigator):
    """Oguz's Navigator, made for the B2's real size and for a safety layer that can say no.

    Plan:   A* on his grid, each step costing more the closer it is to an obstacle (below 0.95 m),
            so the path keeps to the middle of aisles where the 1.2 m body can turn.
    Follow: pure pursuit on a point 0.6 m ahead on the path: the robot turns while walking
            instead of on the spot; it only turns on the spot if the path is more than 50 deg off.
    Arrive: within 0.25 m, or where the guard stops it for an obstacle less than 0.45 m short.
    Stuck:  not 10 cm further in 4 s -> back off 0.3 m and plan again from where it is (twice).
    """

    def __init__(self, robot, base, grid, cfg, on_tick):
        super().__init__(robot, base, grid, cfg, on_tick)
        self.clear = clearance_field(robot.site, grid)

    def plan_path(self, start, goal):
        g = self.grid
        s, t = g.cell(*start), g.cell(*goal)
        nx, ny = g.shape
        if not (0 <= t[0] < nx and 0 <= t[1] < ny) or g.blocked[t]:
            return None
        penalty = 1.0 + 6.0 * (np.clip(TURN_CLEARANCE_M - self.clear, 0, None) / TURN_CLEARANCE_M) ** 2
        best, parent, heap = {s: 0.0}, {}, [(0.0, s)]
        while heap:
            _, cur = heapq.heappop(heap)
            if cur == t:
                cells = [cur]
                while cells[-1] in parent:
                    cells.append(parent[cells[-1]])
                return self._shortcut([g.xy(*c) for c in reversed(cells)])
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    n = (cur[0] + di, cur[1] + dj)
                    if (di or dj) and 0 <= n[0] < nx and 0 <= n[1] < ny and (not g.blocked[n] or n == s):
                        cost = best[cur] + math.hypot(di, dj) * penalty[n]
                        if cost < best.get(n, 1e18):
                            best[n], parent[n] = cost, cur
                            heapq.heappush(heap, (cost + math.hypot(n[0] - t[0], n[1] - t[1]), n))
        return None

    def _min_clear(self, a, b):
        n = max(2, int(math.dist(a, b) / (nav.CELL / 2)))
        return min(self.clear[self.grid.cell(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)]
                   for k in range(n + 1))

    def _shortcut(self, path):
        """Skip waypoints only where the straight line keeps as much room as the planned cells."""
        out, i = [path[0]], 0
        while i < len(path) - 1:
            j = len(path) - 1
            while j > i + 1:
                need = min(TURN_CLEARANCE_M, min(self.clear[self.grid.cell(*p)] for p in path[i:j + 1]))
                if self.grid.line_free(path[i], path[j]) and self._min_clear(path[i], path[j]) >= need - 0.05:
                    break
                j -= 1
            out.append(path[j])
            i = j
        return out

    def follow(self, path) -> str:
        """Pure pursuit along the path. Returns 'reached' or 'stuck'."""
        goal, k = path[-1], 1
        anchor, since = (self.robot.pose.x, self.robot.pose.y, k), 0
        for _ in range(4000):
            p = self.robot.pose
            d_goal = math.hypot(goal[0] - p.x, goal[1] - p.y)
            if d_goal < GOAL_TOLERANCE_M:
                return "reached"
            if d_goal < CLOSE_ENOUGH_M and LIVE.get("obstacle_stop_t", -1.0) >= self.robot.time - 0.2:
                LIVE["guard"]["waypoints_reached_short"] = LIVE["guard"].get("waypoints_reached_short", 0) + 1
                return "reached"
            while k < len(path) - 1 and math.hypot(path[k][0] - p.x, path[k][1] - p.y) < LOOKAHEAD_M:
                k += 1
            tx, ty = path[k]
            e = wrap_angle(math.atan2(ty - p.y, tx - p.x) - p.yaw)
            wz = float(np.clip(2.0 * e, -self.cfg.turn_rate, self.cfg.turn_rate))
            vx = 0.0 if abs(e) > math.radians(50) else min(self.cfg.speed, 1.2 * d_goal) * max(0.3, math.cos(e))
            self.base.move(vx, 0.0, wz)
            self._tick()
            q = self.robot.pose
            if math.hypot(q.x - anchor[0], q.y - anchor[1]) > 0.10 or k > anchor[2]:
                anchor, since = (q.x, q.y, k), 0     # it moves along the path: fine, even on a detour
            else:
                since += 1
            if since > 40:                           # 4 s without moving 10 cm
                return "stuck"
        return "stuck"

    def back_off(self):
        LIVE["guard"]["backups"] = LIVE["guard"].get("backups", 0) + 1
        for _ in range(15):
            self.base.move(-0.2, 0.0, 0.0)
            self._tick()
        self.base.stop()

    def navigate(self, x, y, yaw=None) -> bool:
        for attempt in range(3):
            path = self.plan_path((self.robot.pose.x, self.robot.pose.y), (x, y))
            if not path:
                return False
            if self.follow(path) == "reached":
                self.base.stop()
                if yaw is not None:
                    self.turn_to(yaw)
                return True
            LIVE["guard"]["replans"] = LIVE["guard"].get("replans", 0) + 1
            self.back_off()
        self.base.stop()
        return False

    def turn_to(self, yaw):
        """Oguz's turn_to, but it gives up after 1.5 s without turning (the guard said no)."""
        still = 0
        for _ in range(200):
            e = wrap_angle(yaw - self.robot.pose.yaw)
            if abs(e) < 0.01:
                break
            before = self.robot.pose.yaw
            self.base.move(0.0, 0.0, float(np.clip(e / mission.DT, -self.cfg.turn_rate, self.cfg.turn_rate)))
            self._tick()
            still = still + 1 if abs(wrap_angle(self.robot.pose.yaw - before)) < 0.002 else 0
            if still > 15:
                LIVE["guard"]["turns_given_up"] = LIVE["guard"].get("turns_given_up", 0) + 1
                break
        self.base.stop()


def decide_hook(*a, **k):
    LIVE["phase"] = "Java protocol: verdicts, CSV, nesseler PDFs"
    records, result = _decide_and_write(*a, **k)
    LIVE["verdicts"] = [(tuple(r.position_map), r.verdict, r.ladder_id) for r in records]
    return records, result


mission.run = run_hook
mission.SimSource = sim_source_hook
mission.Navigator.__init__ = navigator_init_hook
mission.survey_points = survey_points_hook
mission._inspect = inspect_hook
mission.Navigator.go_to = go_to_hook
mission.Navigator.straight_to = straight_to_hook
run_patrol.decide_and_write = decide_hook
_OguzNavigator = mission.Navigator
mission.Navigator = B2Navigator   # mission.run builds its Navigator from this name


# ---------------------------------------------------------------- the window
def draw(scn, robot):
    scn.ngeom = 0

    def geom(kind, size, pos, rgba, mat=None):
        if scn.ngeom >= scn.maxgeom:
            return
        mujoco.mjv_initGeom(scn.geoms[scn.ngeom], kind, np.array(size, float), np.array(pos, float),
                            np.eye(3).ravel() if mat is None else mat, np.array(rgba, np.float32))
        scn.ngeom += 1

    p = robot.pose
    c, s = math.cos(p.yaw), math.sin(p.yaw)
    mat = np.array([c, -s, 0, s, c, 0, 0, 0, 1], float)
    d = LIVE["decision"]
    level = d.level if d else "IDLE"
    cfg = INSPECT if LIVE["inspecting"] else PATROL
    edge, stop, slow = BODY["half_length"], cfg.stop_distance, cfg.slow_distance

    def body_box(bx, by, bz, half, rgba):
        geom(mujoco.mjtGeom.mjGEOM_BOX, half, (p.x + c * bx - s * by, p.y + s * bx + c * by, bz), rgba, mat)

    body_box(edge + stop / 2, 0, 0.01, (stop / 2, 0.40, 0.004), (0.85, 0.2, 0.15, 0.8 if level == "STOP" else 0.35))
    body_box(edge + stop + (slow - stop) / 2, 0, 0.01, ((slow - stop) / 2, 0.40, 0.004),
             (0.95, 0.7, 0.1, 0.75 if level == "SLOW" else 0.25))
    base_z = float(robot.data.xpos[robot.base_id][2])
    for bx, by, bz in LIVE["points"][:500]:
        body_box(bx, by, base_z + bz, (0.03, 0.03, 0.03), (0.15, 0.55, 0.9, 0.85))
    if LIVE["goal"]:
        geom(mujoco.mjtGeom.mjGEOM_CYLINDER, (0.12, 0.02, 0), (*LIVE["goal"], 0.02), (0.2, 0.9, 0.4, 0.8))
    patrol = LIVE["patrol"]
    verdict_at = {v[0]: v[1] for v in LIVE["verdicts"]}
    marks = list(verdict_at) if verdict_at else ([tuple(t.position) for t in patrol.tracks()] if patrol else [])
    for pos in marks:
        if pos in verdict_at:
            rgba = VERDICT_RGBA.get(verdict_at[pos], (0.6, 0.6, 0.6, 1))
        elif any(math.dist(pos, q) < 0.3 for q in LIVE["inspected"]):
            rgba = (0.2, 0.45, 0.95, 1)
        else:
            rgba = (1.0, 0.55, 0.0, 1)
        geom(mujoco.mjtGeom.mjGEOM_SPHERE, (0.12, 0, 0), (pos[0], pos[1], 2.3), rgba)


def texts():
    d = LIVE["decision"]
    patrol = LIVE["patrol"]
    found = len(patrol.tracks()) if patrol else 0
    lines = [LIVE["phase"][:70]]
    if LIVE["inspecting"]:
        lines.append(f"viewpoint {LIVE['views']} of up to {LIVE['views_wanted']} around the ladder, guard profile INSPECT")
    if d:
        lines.append(f"guard {d.level}  {', '.join(d.reasons)[:50]}")
        lines.append(f"robot walks v {d.cmd.x:+.2f} m/s  w {d.cmd.wz:+.2f} rad/s")
    lines.append(f"ladders found {found}, inspected {len(LIVE['inspected'])}")
    if LIVE["verdicts"]:
        count = {}
        for _, v, _ in LIVE["verdicts"]:
            count[v] = count.get(v, 0) + 1
        lines.append("verdicts: " + ", ".join(f"{k} {n}" for k, n in sorted(count.items())))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default="default", help="default, s1..s5 or seed:<n>")
    ap.add_argument("--out", default="out/patrol/live")
    ap.add_argument("--views", type=int, default=8, help="directions around each ladder")
    ap.add_argument("--nav", choices=("b2", "oguz"), default="b2",
                    help="b2: navigation made for the B2's size (default); oguz: his Navigator unchanged")
    ap.add_argument("--order", choices=("as-found", "survey-first"), default="as-found",
                    help="inspect a ladder as soon as it is found (default), or survey everything first")
    ap.add_argument("--headless", action="store_true", help="no window")
    ap.add_argument("--fast", action="store_true", help="as fast as the computer allows (no real-time pacing)")
    a, rest = ap.parse_known_args()
    if not a.headless:
        # Without a GPU the window is drawn by the CPU: leave it 3 cores, or YOLO takes them all
        # and the picture freezes while the patrol goes on.
        import torch
        torch.set_num_threads(max(1, (os.cpu_count() or 4) - 3))
    LIVE["views_wanted"] = a.views
    LIVE["realtime"] = not a.fast
    LIVE["order"] = a.order
    LIVE["nav"] = a.nav
    if a.nav == "oguz":
        mission.Navigator = _OguzNavigator
    out = Path(a.out)
    LIVE["out"] = out
    sys.argv = ["run_patrol.py", "--source", "sim", "--site", a.site, "--out", str(out), *rest]
    result = {}

    def pipeline():
        try:
            result["code"] = run_patrol.main()
        finally:
            (out / "guard_report.json").write_text(json.dumps(LIVE["guard"], indent=2), encoding="utf-8")
            LIVE["phase"] = "Writing the replay video"
            try:
                write_scene3d(out, done=True)
            except Exception as e:
                print(f"scene3d failed: {e}")
            try:
                write_video(out)
            except Exception as e:
                print(f"replay video failed: {e}")
            LIVE["phase"] = f"Done: report in {out}"
            LIVE["done"] = True

    if a.headless:
        pipeline()
        print("guard:", json.dumps(LIVE["guard"]))
        return result.get("code", 1)

    worker = threading.Thread(target=pipeline, daemon=True)
    worker.start()
    while LIVE["robot"] is None and worker.is_alive():
        time.sleep(0.2)
    robot = LIVE["robot"]
    if robot is None:
        return result.get("code", 1)
    import mujoco.viewer
    robot.model.light_castshadow[:] = 0   # no shadows or reflections: 4x cheaper to draw on a CPU
    robot.model.mat_reflectance[:] = 0
    view = mujoco.MjData(robot.model)  # the window's own copy: its slow rendering never holds up the patrol
    with mujoco.viewer.launch_passive(robot.model, view, show_left_ui=False, show_right_ui=False) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = robot.base_id
        viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = 8.0, -55, -90
        while viewer.is_running():
            with viewer.lock():
                view.qpos[:] = robot.data.qpos
                mujoco.mj_forward(robot.model, view)
                draw(viewer.user_scn, robot)
            # Outside the lock: set_texts takes the viewer's lock itself (inside, it deadlocks).
            viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150, mujoco.mjtGridPos.mjGRID_TOPLEFT, texts(), ""))
            viewer.sync()
            time.sleep(0.1)
    return result.get("code", 0)


if __name__ == "__main__":
    raise SystemExit(main())
