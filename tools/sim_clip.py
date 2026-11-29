#!/usr/bin/env python3
"""A short video of an autonomous patrol run in the simulation: a replay, not a staging.

    python tools/sim_clip.py out/scan_bench/site2/construction --site construction --out out/clip.mp4
    python tools/sim_clip.py RUN --seconds 12 --phase all          # the whole run, inspections too

It reads what the run wrote (trajectory.csv: the robot's TRUE pose every 0.1 s; records.json:
every record with the time it was first seen and its verdict; ground_truth.json: to lay the
map frame onto the site) and renders it fast-forward: the B2 walking its path with a glowing
trail, a marker over every record in its verdict's colour from the moment it was first seen,
and the robot's own camera as a picture in the picture with the detector's boxes computed live.
Caption: simulation, autonomous, the speed-up. Simulation results are not evidence for the robot.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import mujoco  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate, scene  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

COLOUR = {"OK": (0.15, 0.75, 0.25, 0.9), "PLEASE_CHECK": (1.0, 0.6, 0.05, 0.9), "NOT_OK": (0.9, 0.12, 0.1, 0.9)}
TRAIL = (0.1, 0.85, 1.0, 0.85)


def fit_frame(gt: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """world = R @ map + t, from the ladders' positions in both frames (least squares)."""
    a = np.array([g["position_map"] for g in gt], float)
    b = np.array([g["position_world"] for g in gt], float)
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    r = (u @ vt).T
    if np.linalg.det(r) < 0:
        vt[-1] *= -1
        r = (u @ vt).T
    return r, cb - r @ ca


def add_geom(scn, kind, size, pos, rgba, mat=None) -> None:
    if scn.ngeom >= scn.maxgeom:
        return
    mujoco.mjv_initGeom(scn.geoms[scn.ngeom], kind, np.asarray(size, float), np.asarray(pos, float),
                        np.eye(3).flatten() if mat is None else np.asarray(mat, float).flatten(), np.asarray(rgba, np.float32))
    scn.ngeom += 1


def add_segment(scn, a, b, radius, rgba) -> None:
    if scn.ngeom >= scn.maxgeom or np.linalg.norm(np.subtract(b, a)) < 1e-4:
        return
    g = scn.geoms[scn.ngeom]
    mujoco.mjv_initGeom(g, mujoco.mjtGeom.mjGEOM_CAPSULE, np.zeros(3), np.zeros(3), np.eye(3).flatten(), np.asarray(rgba, np.float32))
    mujoco.mjv_connector(g, mujoco.mjtGeom.mjGEOM_CAPSULE, radius, np.asarray(a, float), np.asarray(b, float))
    scn.ngeom += 1


_VIGNETTE: dict = {}
GAIT_HZ = 1.6                    # leg cycles per second of video. CONFIRM (looks like a walk)
HOLD_S = 0.3                     # a detector box stays this long after its last detection (no flicker)


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def grade(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """A film look: a little more contrast, warmer, a glow round bright parts, darker corners, grain."""
    h, w = img.shape[:2]
    f = img.astype(np.float32) / 255.0
    f = np.clip((f - 0.5) * 1.1 + 0.5, 0.0, 1.0)
    f[..., 0] *= 0.95                                   # BGR: less blue,
    f[..., 2] = np.clip(f[..., 2] * 1.04, 0.0, 1.0)     # more red: warmer
    bright = np.clip(f - 0.78, 0.0, None)
    f = np.clip(f + 0.9 * cv2.GaussianBlur(bright, (0, 0), w / 90), 0.0, 1.0)
    if (h, w) not in _VIGNETTE:
        yy, xx = np.mgrid[0:h, 0:w]
        r2 = ((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2
        _VIGNETTE[(h, w)] = (1.0 - 0.28 * np.clip(r2, 0, 1.6) / 1.6)[..., None].astype(np.float32)
    f *= _VIGNETTE[(h, w)]
    f += rng.normal(0.0, 0.012, (h, w, 1)).astype(np.float32)
    return (np.clip(f, 0.0, 1.0) * 255).astype(np.uint8)


def text(img, s, org, scale, colour=(255, 255, 255), thick=2) -> None:
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_DUPLEX, scale, (0, 0, 0), thick + 3, cv2.LINE_AA)
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_DUPLEX, scale, colour, thick, cv2.LINE_AA)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--site", default="construction")
    ap.add_argument("--out", default="out/sim_clip.mp4")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--real-start", type=float, default=0.0, help="video seconds at real speed at the start")
    ap.add_argument("--real-end", type=float, default=0.0, help="video seconds at real speed at the end")
    ap.add_argument("--look", choices=("clean", "film"), default="clean", help="film: contrast, warmth, glow, vignette, grain")
    ap.add_argument("--story", action="store_true",
                    help="20 s: 5 s real speed (camera full screen 1.5-4 s), fast-forward, 2.5 s real speed with the camera "
                         "full screen at the moment a ladder is first seen mid-run, fast-forward, 5 s real speed")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--phase", choices=("scan", "all"), default="scan", help="scan: until the route ends; all: inspections too")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--no-detector", action="store_true", help="the inset without the detector's boxes")
    ap.add_argument("--weights", default=str(ROOT.parent / "yolov8m-oiv7.pt"))
    a = ap.parse_args()
    run = Path(a.run)
    W, H = (int(v) for v in a.size.split("x"))
    info = json.loads((run / "run.json").read_text())
    gt = json.loads((run / "ground_truth.json").read_text())
    records = json.loads((run / "records.json").read_text())
    rows = [(float(q["stamp"]), float(q["true_x"]), float(q["true_y"]), float(q["true_yaw"])) for q in csv.DictReader(open(run / "trajectory.csv"))]
    traj = np.array(rows)
    R, t = fit_frame(gt)
    turn = math.atan2(R[1, 0], R[0, 0])
    world = traj[:, 1:3] @ R.T + t                                    # LiDAR position on the site
    yaw = traj[:, 3] + turn
    centre = world - scene.HEAD_X * np.column_stack([np.cos(yaw), np.sin(yaw)])
    t_end = info["route_seconds"] if a.phase == "scan" else info["seconds"]
    n_frames = int(a.seconds * a.fps)
    # Video time -> run time: real speed for real_start and real_end seconds, the rest fast-forward.
    fast_video = max(1e-6, a.seconds - a.real_start - a.real_end)
    fast_run = max(0.0, t_end - a.real_start - a.real_end)
    fast = fast_run / fast_video

    plan: list[tuple[float, float, float, float]] = []          # (video from, video to, run from, run to)
    full_windows: list[tuple[float, float]] = []                 # video seconds with the robot camera full screen

    def run_time(v: float) -> tuple[float, float]:
        """(run time, speed-up) at video time v."""
        for v0, v1, r0, r1 in plan:
            if v0 <= v < v1 or (v1 == plan[-1][1] and v >= v1):
                return min(t_end, r0 + (min(v, v1) - v0) * (r1 - r0) / (v1 - v0)), (r1 - r0) / (v1 - v0)
        if v < a.real_start:
            return v, 1.0
        if v < a.real_start + fast_video:
            return a.real_start + (v - a.real_start) * fast, fast
        return min(t_end, t_end - (a.seconds - v)), 1.0
    # Which record is which ladder: as tools/evaluate.py matched them (if it ran).
    ev = json.loads((run / "evaluation.json").read_text()) if (run / "evaluation.json").is_file() else {"sites": []}
    ladder_of = {l["record_id"]: l["ladder_id"] for s in ev["sites"] for l in s["ladders"] if l.get("found")}
    marks = []                                                        # (time first seen, world xy, verdict, ladder id or None)
    for r in records:
        if r.get("position_map") and r.get("first_seen") is not None:
            marks.append((float(r["first_seen"]), R @ np.array(r["position_map"]) + t, r.get("verdict") or "PLEASE_CHECK",
                          ladder_of.get(r["ladder_id"])))
    real = [g["ladder_id"] for g in gt]
    if a.story:                          # the moment mid-run when a ladder is first seen, as near the middle as there is one
        cands = [m[0] for m in marks if m[3] is not None and 20.0 < m[0] < t_end - 20.0]
        tm = min(cands, key=lambda s: abs(s - t_end / 2)) if cands else t_end / 2
        plan += [(0.0, 5.0, 0.0, 5.0), (5.0, 9.5, 5.0, tm - 1.0), (9.5, 12.0, tm - 1.0, tm + 1.5),
                 (12.0, 15.0, tm + 1.5, t_end - 5.0), (15.0, 20.0, t_end - 5.0, t_end)]
        full_windows += [(1.5, 4.0), (9.5, 12.0)]
        a.seconds = 20.0
        n_frames = int(a.seconds * a.fps)

    def full_alpha(v: float) -> float:
        """1 while the camera is full screen, fading over 0.3 s at both ends."""
        for v0, v1 in full_windows:
            if v0 <= v <= v1:
                return float(np.clip(min(v - v0, v1 - v) / 0.3, 0.0, 1.0))
        return 0.0
    site = generate.get_site(a.site)
    # The noise-free camera: the simulated D457's pixel noise and exposure changes are new in every
    # frame, which a video shows as flicker. (The patrol itself ran with them.)
    robot = SimRobot(site=site, sensors=S.ideal(S.BAG), build_dir=ROOT / "out" / "sim" / f"clip_build_{a.site}")
    ren = mujoco.Renderer(robot.model, H, W, max_geom=20000)
    det = None
    if not a.no_detector:
        try:
            from ssp.detector import YoloLadderDetector
            det = YoloLadderDetector(a.weights)
        except Exception as e:                                        # noqa: BLE001: the clip works without it
            print("no detector in the inset:", e)
    fourcc = cv2.VideoWriter_fourcc(*"avc1")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    vw = cv2.VideoWriter(str(out), fourcc, a.fps, (W, H))
    if not vw.isOpened():
        vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), a.fps, (W, H))
    cx, cy = (site.bounds[0] + site.bounds[2]) / 2, (site.bounds[1] + site.bounds[3]) / 2
    trail_pts = []
    grain = np.random.default_rng(3)
    last_box = []
    for k in range(n_frames):
        tk, speed = run_time(k / a.fps)
        alpha = full_alpha(k / a.fps)
        i = int(np.searchsorted(traj[:, 0], tk).clip(1, len(traj) - 1))
        x, y, th = centre[i, 0], centre[i, 1], yaw[i]
        moving = np.linalg.norm(centre[i] - centre[max(0, i - 3)]) > 0.02 or abs(yaw[i] - yaw[max(0, i - 3)]) > 0.05
        robot._phase = k / a.fps * 2 * math.pi * GAIT_HZ      # an even gait in the video, whatever the speed-up
        robot.set_pose(float(x), float(y), float(th), stepping=1.0 if moving else 0.0)
        if not trail_pts or np.hypot(*(centre[i] - trail_pts[-1])) > 0.12:
            trail_pts.append(centre[i].copy())
        # Camera: a slow half orbit over the site, closing in a little; starts and ends gently.
        f = k / max(1, n_frames - 1)
        f = f * f * (3.0 - 2.0 * f)
        cam = mujoco.MjvCamera()
        cam.lookat[:] = (0.7 * cx + 0.3 * x, 0.7 * cy + 0.3 * y, 0.3)
        cam.distance = 17.0 - 3.0 * f
        cam.azimuth = -110 + 70 * f
        cam.elevation = -52 + 8 * f
        ren.update_scene(robot.data, cam)
        scn = ren.scene
        for p, q in zip(trail_pts, trail_pts[1:]):
            add_segment(scn, (*p, 0.03), (*q, 0.03), 0.035, TRAIL)
        found, other = set(), 0
        for ts, xy, verdict, lid in marks:
            if ts <= tk:
                if lid is not None:
                    found.add(lid)
                else:
                    other += 1
                age = min(1.0, (tk - ts) / (0.6 * max(speed, 1.0)))   # grows in over 0.6 s of video
                c = COLOUR.get(verdict, COLOUR["PLEASE_CHECK"])
                add_geom(scn, mujoco.mjtGeom.mjGEOM_CYLINDER, (0.45 * age, 0.01, 0), (xy[0], xy[1], 0.02), (c[0], c[1], c[2], 0.45))
                add_geom(scn, mujoco.mjtGeom.mjGEOM_SPHERE, (0.12 * age, 0, 0), (xy[0], xy[1], 2.6), c)
                add_segment(scn, (xy[0], xy[1], 2.48), (xy[0], xy[1], 0.05), 0.012 * age, (c[0], c[1], c[2], 0.6))
        raw = cv2.cvtColor(ren.render(), cv2.COLOR_RGB2BGR)
        # The robot's own camera, with the detector's boxes (every frame while it is full screen).
        if k % 2 == 0 or alpha > 0.0:
            robot.set_pose(float(x), float(y), float(th), stepping=0.0)      # the camera without the gait's sway
            cap = cv2.cvtColor(robot.capture().rgb, cv2.COLOR_RGB2BGR)
            now = k / a.fps
            fresh = [d for d in det.detect(cap[:, :, ::-1]) if d.conf >= 0.25] if det is not None else []
            # A box stays HOLD_S after it was last detected: a detector that misses a frame does not flicker.
            for d in fresh:
                last_box = [(t, b) for t, b in last_box if iou(b.box, d.box) < 0.3]
            last_box = [(t, b) for t, b in last_box if now - t <= HOLD_S] + [(now, d) for d in fresh]
            camera = cap.copy()
            for _, d in last_box:
                x0, y0, x1, y1 = (int(v) for v in d.box)
                cv2.rectangle(camera, (x0, y0), (x1, y1), (0, 200, 255), 4)
                cv2.putText(camera, f"ladder {d.conf:.2f}", (x0, max(30, y0 - 10)), cv2.FONT_HERSHEY_DUPLEX, 1.1, (0, 200, 255), 2)
            inset = cv2.resize(camera, (W // 3, int(W // 3 * cap.shape[0] / cap.shape[1])), interpolation=cv2.INTER_AREA)

        def picture_in_picture(big, small, label):
            out = big.copy()
            ih, iw = small.shape[:2]
            x0, y0 = W - iw - 30, H - ih - 30
            cv2.rectangle(out, (x0 - 4, y0 - 4), (x0 + iw + 4, y0 + ih + 4), (255, 255, 255), -1)
            out[y0:y0 + ih, x0:x0 + iw] = small
            text(out, label, (x0 + 12, y0 + 36), 0.9)
            return out

        if a.look == "film":
            raw = grade(raw, grain)
        frame = picture_in_picture(raw, inset, "robot camera + detector")
        if alpha > 0.0:                    # the robot camera full screen, the site small
            big = cv2.resize(camera, (W, H), interpolation=cv2.INTER_CUBIC)
            full = picture_in_picture(grade(big, grain) if a.look == "film" else big, cv2.resize(raw, (W // 3, H // 3), interpolation=cv2.INTER_AREA),
                                      "site overview")
            text(full, "robot camera (RealSense D457) + ladder detector", (40, H - 50), 1.1, (0, 200, 255), 2)
            frame = cv2.addWeighted(frame, 1.0 - alpha, full, alpha, 0.0)
        text(frame, "Unitree B2 - autonomous ladder patrol", (40, 70), 1.5)
        pace = "real speed" if speed <= 1.0 else f"fast-forward {speed:.0f}x"
        text(frame, f"simulation, real run replayed - {pace}  |  t = {tk:5.0f} s", (40, 120), 0.95, (220, 220, 220), 2)
        line = f"ladders found: {len(found)}/{len(real)}" + (f"   (+{other} other records)" if other else "")
        text(frame, line, (40, 170), 0.95, (120, 220, 255), 2)
        legend = [("PLEASE_CHECK", (5, 153, 255)), ("NOT_OK", (25, 30, 230)), ("OK", (64, 190, 38))]
        for j, (name, col) in enumerate(legend):
            cv2.circle(frame, (52, 222 + 40 * j), 12, col, -1)
            text(frame, name, (76, 232 + 40 * j), 0.8)
        vw.write(frame)
        if k % 30 == 0:
            print(f"frame {k}/{n_frames}", flush=True)
    vw.release()
    robot.close()
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
