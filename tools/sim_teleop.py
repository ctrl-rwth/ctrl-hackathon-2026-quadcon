#!/usr/bin/env python3
"""Drive the robot through the MuJoCo mock site with the keyboard.

    python tools/sim_teleop.py [--site H13] [--record out/sim/teleop] [--view [--map DIR]] [--seconds N]

--site: default (the hand-made site), s1..s5, seed:<n>, or a hard-set site H04..H18, REG01..REG03
(sim/hardset.py; on H18 the people walk). On a Mac start it with mjpython.

Keys (click the 3D view first):
    UP / DOWN       faster forward / backward (steps of 0.1 m/s, max 1.0)
    LEFT / RIGHT    turn left / right (steps of 0.2 rad/s)
    , / .           sidestep left / right
    ENTER           stop
    - / =           zoom the window out / in (for a touchpad, where scrolling may not reach the window)
    ;               save one camera frame now (needs --record)

With --record the LiDAR (10 Hz), the IMU and a camera frame every 0.5 s are stored in the layout
of an extracted bag (sim/recorder.py). Sensor preset: SSP_SIM_SENSORS=bag|sheet.
The robot slides along walls and ladders instead of walking through them.

With --view the same sensor data goes to the viewer of ssp/viz.py (Rerun) while driving, and the
current LiDAR hits are drawn as small markers in the MuJoCo window (sim/markers.py):
    without --map   sensors only, placed with the simulator's true pose (world frame), drawn as truth
    with --map DIR  every scan is localised in that map (ssp/localize.py, start pose from
                    config/nav.yaml) and the view is in the map frame: estimated pose and path, the
                    localisation quality, and the true path too if the map's drive left a
                    poses.csv next to the map folder
The view is saved as <record>/view.rrd, or out/sim/teleop_<time>.rrd without --record, or --rrd.
--no-spawn writes the file without opening the Rerun window. When recording, the viewer gets
exactly the scans, IMU samples and frames that the recorder stores.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")          # camera frames are rendered off-screen
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mujoco  # noqa: E402
import mujoco.viewer  # noqa: E402
import numpy as np  # noqa: E402

from sim.recorder import Recorder  # noqa: E402
from sim.robot import Pose2D, SimRobot  # noqa: E402

DT = 0.05
KEY_RIGHT, KEY_LEFT, KEY_DOWN, KEY_UP, KEY_ENTER = 262, 263, 264, 265, 257
KEY_COMMA, KEY_PERIOD, KEY_SEMICOLON = 44, 46, 59
KEY_MINUS, KEY_EQUAL = 45, 61
ZOOM_STEP, ZOOM_RANGE_M = 1.25, (1.5, 40.0)


VIEW_DISTANCE_M, VIEW_ELEVATION_DEG = 4.5, -45.0      # window camera behind and above the robot
WORLD_ONLY = np.array([1, 0, 0, 0, 0, 0], np.uint8)  # the site's geoms are group 0; the robot's are not


def keep_in_view(model: mujoco.MjModel, data: mujoco.MjData, cam: mujoco.MjvCamera, body_id: int) -> None:
    """Turn the window camera round the robot until no wall stands between them.

    The camera sits `cam.distance` back from the robot along its viewing direction. A ray from the
    robot to the camera that hits a geom of the site means a wall hides the robot (the window then
    shows only the grey back of that wall). The azimuth is turned in 15 deg steps, nearest first,
    to the first free direction; a free view, also one the user turned to with the mouse, is kept."""
    body = data.xpos[body_id]
    targets = [body + np.array([0.0, 0.0, dz]) for dz in (0.3, 0.0, -0.45)]   # back, middle, feet: all must be in view
    el = np.radians(cam.elevation)
    hit = np.array([-1], np.int32)
    for step in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10, 11, -11, 12):
        az = np.radians(cam.azimuth + 15.0 * step)
        back = -np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])   # robot -> camera
        camera = body + back * cam.distance
        free = True
        for t in targets:
            ray = camera - t
            d = mujoco.mj_ray(model, data, t, ray / np.linalg.norm(ray), WORLD_ONLY, 1, -1, hit)
            free = free and (d < 0 or d > np.linalg.norm(ray))
        if free:
            cam.azimuth = (cam.azimuth + 15.0 * step + 180.0) % 360.0 - 180.0
            return


class Tap:
    """Keeps a copy of what the robot's sensors returned, so that the viewer sees the very data
    the recorder stored (the IMU samples are handed out only once: calling the robot a second
    time would split them between the two)."""

    def __init__(self, robot: SimRobot):
        self.scan, self.imu, self.frame = None, [], None
        lidar, imu, capture = robot.lidar_scan, robot.imu_since_last_call, robot.capture

        def lidar_scan(*args, **kwargs):
            self.scan = lidar(*args, **kwargs)
            return self.scan

        def imu_since_last_call():
            rows = imu()
            self.imu.extend(rows)
            return rows

        def capture_frame():
            self.frame = capture()
            return self.frame

        robot.lidar_scan, robot.imu_since_last_call, robot.capture = lidar_scan, imu_since_last_call, capture_frame

    def take(self):
        out = (self.scan, self.imu, self.frame)
        self.scan, self.imu, self.frame = None, [], None
        return out


class LiveView:
    """--view: feeds ssp.viz.Viewer from the simulator; with a map, localises every scan first."""

    def __init__(self, robot: SimRobot, rrd: Path, spawn: bool, map_dir: str | None):
        from ssp import viz
        self.viz, self.robot = viz, robot
        self.view = viz.Viewer(rrd, spawn=spawn, name="ssp_teleop")
        s = robot.sensors
        self.camera = viz.camera_in_lidar((s.camera_ahead_of_lidar_m, s.colour_lateral_m, s.camera_height_m - s.lidar_height_m),
                                          s.camera_pitch_down_deg)
        self.localizer = self.imu_track = self.map_from_world = None
        self.pose, self.localised = None, False
        if map_dir:
            from ssp import localize, mapping, navconfig
            from ssp.imu import ImuTrack
            built = mapping.Map.load(map_dir)
            self.view.static_map(built.points, built.grid)
            self.imu_track = ImuTrack(keep_s=60.0)
            spec = navconfig.load()["localisation"]["start_pose"]
            self.localizer = localize.Localizer.from_map(built, localize.start_pose(spec, built), self.imu_track)
            map_truth = viz.true_poses(Path(map_dir).parent / "poses.csv")
            at_start = viz.true_at(map_truth, float(built.stamps[0])) if map_truth is not None and len(built.stamps) else None
            self.map_from_world = viz.map_from_world(at_start) if at_start is not None else None
            print(f"view: localising in {map_dir} from {spec}; truth " + ("drawn" if self.map_from_world is not None else "not drawn"))

    def command(self, stamp: float, v: float, lat: float, w: float) -> None:
        self.view.at(stamp)
        self.view.command(v, lat, w)

    def lidar_pose_world(self) -> np.ndarray:
        """True 4 x 4 LiDAR pose in the world now (the end of the revolution just taken)."""
        d, site = self.robot.data, self.robot.lidar_site
        T = np.eye(4)
        T[:3, :3] = d.site_xmat[site].reshape(3, 3)
        T[:3, 3] = d.site_xpos[site]
        return T

    def imu(self, imu_rows: list) -> None:
        """IMU samples: the yaw-rate plot, and the localiser's IMU track."""
        from ssp.imu import quaternion_matrix
        view = self.view
        for row in imu_rows:
            q, w = np.array(row[1:5]), np.array(row[5:8])
            view.at(row[0])
            view.imu(float(w @ quaternion_matrix(q[None, :])[0, 2, :]))      # yaw_rate = w . up (ssp/imu.py)
            if self.imu_track is not None:
                self.imu_track.add(row[0], row[1:5], row[5:8], row[8:11])

    def scan(self, scan: dict, t_start: float) -> np.ndarray:
        """One revolution that began at t_start. Returns its points in the world frame, for the markers."""
        view = self.view
        xyz, t = scan["xyz"], t_start + scan["t"].astype(np.float64)
        truth = self.lidar_pose_world()
        stamp = float(t.max()) if len(t) else t_start
        if self.localizer is not None:
            fix = self.localizer.update(xyz, t)
            pose, deskewed, estimated = fix.pose, self.localizer.last_frame, fix.pose
            true_xy = tuple((self.map_from_world @ np.array([truth[0, 3], truth[1, 3], 1.0]))[:2]) if self.map_from_world is not None else None
        else:
            fix, pose, deskewed, estimated, true_xy = None, truth, None, None, (truth[0, 3], truth[1, 3])
        self.pose, self.localised = pose, fix is not None
        view.at(stamp)
        view.scan(xyz, scan["ring"], deskewed, pose)
        view.robot(pose, self.camera)
        view.trajectory(estimated, true_xy)
        if fix is not None:
            view.quality(fix)
        R0, o0 = scan["R_world_lidar"], scan["origin_world"]
        return np.asarray(xyz, np.float64) @ R0.T + o0

    def frame(self, frame) -> None:
        """A camera frame: the 2D panels and the frustum, placed with the last scan's pose."""
        from ssp.registration import register_depth
        view, s = self.view, self.robot.sensors
        view.at(frame.t)
        if s.depth_aligned_to_colour:
            registered = frame.depth
        else:
            registered = register_depth(frame.depth, s.depth.k, s.colour.k, (s.colour.width, s.colour.height),
                                        np.array(s.T_colour_depth, float), s.colour.distortion)
        camera_pose = self.pose @ self.camera if self.localised else frame.colour_T_world
        view.image(frame.rgb, (), frame.depth, registered, s.colour.k, camera_pose)

    def close(self) -> None:
        self.view.close()


def make_robot(name: str) -> SimRobot:
    """The robot on the named site; a hard-set site brings its people along."""
    from sim import generate, hardset
    if name == "default":
        return SimRobot()
    build = ROOT / "out" / "sim" / f"build_{name.replace(':', '_')}"
    if name == "construction":                          # its two workers walk
        from sim import construction
        return SimRobot(site=construction.construction_site(), build_dir=build, people=list(construction.walkers()))
    if name.split()[0].upper() in hardset.NAMES:
        hs = hardset.get(name)
        return SimRobot(site=hs.site, build_dir=build, people=list(hs.walkers))
    return SimRobot(site=generate.get_site(name), build_dir=build)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default="default", help="default, s1..s5, seed:<n>, or a hard-set site H04..H18, REG01..REG03")
    ap.add_argument("--record", metavar="DIR", help="store camera frames and LiDAR scans here")
    ap.add_argument("--seconds", type=float, default=0.0, help="close by itself after this long (for tests)")
    ap.add_argument("--view", action="store_true", help="watch sensors (and with --map the localisation) in Rerun")
    ap.add_argument("--map", metavar="DIR", help="with --view: localise live in this map (tools/build_map.py)")
    ap.add_argument("--rrd", help="with --view: save the view here (default: <record>/view.rrd or out/sim/teleop_<time>.rrd)")
    ap.add_argument("--no-spawn", action="store_true", help="with --view: only write the .rrd, do not open Rerun")
    a = ap.parse_args()
    if a.map and not a.view:
        ap.error("--map needs --view")

    robot = make_robot(a.site)
    tap = Tap(robot) if a.view else None
    rec = Recorder(robot, Path(a.record)) if a.record else None
    live = None
    if a.view:
        tap.take()                                       # the recorder's start drops earlier IMU samples: so does the view
        rrd = Path(a.rrd) if a.rrd else Path(a.record) / "view.rrd" if a.record else \
            ROOT / "out" / "sim" / f"teleop_{time.strftime('%Y%m%d_%H%M%S')}.rrd"
        live = LiveView(robot, rrd, not a.no_spawn, a.map)
        print(f"view: saving to {rrd}")
    from sim import markers
    cmd = {"v": 0.0, "w": 0.0, "lat": 0.0, "snap": False, "zoom": 1.0}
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
        elif key == KEY_MINUS:
            cmd["zoom"] *= ZOOM_STEP
        elif key == KEY_EQUAL:
            cmd["zoom"] /= ZOOM_STEP

    print(__doc__)
    tick, t_end = 0, time.monotonic() + a.seconds if a.seconds else None
    # What the last recorder tick (or, without a recorder, the last LiDAR tick of the view) left
    # behind: the next revolution runs from that pose and time to now, as in sim/recorder.py.
    prev_pose, prev_time = Pose2D(**vars(robot.pose)), robot.time
    with mujoco.viewer.launch_passive(robot.model, robot.data, key_callback=on_key,
                                      show_left_ui=False, show_right_ui=False) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = robot.base_id
        viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = VIEW_DISTANCE_M, VIEW_ELEVATION_DEG, 150
        viewer.opt.geomgroup[3] = 0                      # hide the B2's collision boxes
        while viewer.is_running() and (t_end is None or time.monotonic() < t_end):
            t0 = time.perf_counter()
            with viewer.lock():
                robot.drive(cmd["v"], cmd["w"], DT, cmd["lat"])
            tick += 1
            lidar_tick = tick % round(0.1 / DT) == 0      # one LiDAR revolution = 0.1 s
            photo = cmd["snap"] or tick % round(0.5 / DT) == 0
            scan_start = prev_time
            if rec and (cmd["snap"] or lidar_tick):
                rec.tick("snapshot" if cmd["snap"] else "", camera=photo, lidar=lidar_tick)
                if photo:
                    print(f"t={robot.time:6.1f} s  pose=({robot.pose.x:.2f}, {robot.pose.y:.2f}, {robot.pose.yaw:+.2f})")
                prev_pose, prev_time = Pose2D(**vars(robot.pose)), robot.time
            elif live and lidar_tick:                    # no recorder: the view takes the sensors itself
                robot.imu_since_last_call()
                robot.lidar_scan(prev_pose, robot.pose)
                if photo:
                    robot.capture()
                prev_pose, prev_time = Pose2D(**vars(robot.pose)), robot.time
            if live:
                if lidar_tick:
                    live.command(robot.time, cmd["v"], cmd["lat"], cmd["w"])
                scan, imu_rows, frame = tap.take()
                live.imu(imu_rows)
                if scan is not None:
                    hits = live.scan(scan, scan_start)
                    with viewer.lock():
                        markers.draw_points(viewer.user_scn, hits, live.viz.RING_COLOURS[scan["ring"] % len(live.viz.RING_COLOURS)])
                if frame is not None:
                    live.frame(frame)
            cmd["snap"] = False
            with viewer.lock():
                if cmd["zoom"] != 1.0:
                    viewer.cam.distance = float(np.clip(viewer.cam.distance * cmd["zoom"], *ZOOM_RANGE_M))
                    cmd["zoom"] = 1.0
                keep_in_view(robot.model, robot.data, viewer.cam, robot.base_id)
            viewer.sync()
            time.sleep(max(0.0, DT - (time.perf_counter() - t0)))
    if rec:
        rec.close()
    if live:
        live.close()
    robot.close()
    return 0


if __name__ == "__main__":
    code = main()
    # Everything is written and closed by now. The interpreter's own teardown then hangs in
    # glfw.terminate() while the MuJoCo viewer thread is still alive (seen with mujoco 4.0.1:
    # a hang here, a segmentation fault elsewhere), so the process ends without it; this is
    # what keeps --seconds usable from a test.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
