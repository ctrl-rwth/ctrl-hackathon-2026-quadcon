"""A live view of the sensors and the navigation stack, and the same view saved as a .rrd file.

Written against rerun-sdk 0.44.0 (`pip install rerun-sdk`); its Python API changed a lot
between versions, so another version may need small changes here and nowhere else. No ROS.

    view = Viewer(rrd="out/.../view.rrd", spawn=True)     # spawn: open the native Rerun viewer
    view = Viewer.off()                                   # does nothing and never imports rerun
    view.static_map(built.points, built.grid)             # once
    view.at(fix.stamp)                                    # sensor time of everything logged next
    view.scan(raw_xyz, rings, localizer.last_frame, fix.pose)
    view.robot(fix.pose); view.trajectory(fix.pose, true_xy); view.quality(fix)
    view.image(rgb, boxes, depth, depth_in_colour, k, camera_pose)
    view.tracks(...); view.plan(...); view.stop_zone(...); view.stop(...); view.command(...); view.imu(...)
    view.close()

Every method returns at once when the viewer is off, and no method changes an array it is
given. This module is the only place that talks to Rerun: tools/view.py (replay of a recorded
folder), tools/sim_teleop.py --view and the patrol loop all log through it.

What is drawn where (entity paths; the 3D view shows `world`, which is the map frame, z up):

    world/map/points, world/map/grid      accumulated point map (grey by height) and occupancy grid, static, logged once
    world/lidar                           the LiDAR pose (axes); under it, in the LiDAR frame:
      scan/raw                            the scan as measured, one colour per ring
      scan/deskewed                       the same scan unbent to its last point (ssp/motion.py), one colour
      scan/rays                           a few hundred faint lines from the sensor origin: the beam fans and
                                          the empty rear sector (the robot's own body) stand out
      body, camera, imu                   body box; axes of the camera and IMU frames
    world/camera/image                    camera frustum (pinhole) with the colour image and detector boxes
    world/trajectory/estimated|true       the path, orange and green; true only when given (simulation)
    world/tracks, world/plan/*, world/stop_zone, world/stops/NNN
    images/depth, images/depth_on_colour  2D panels: raw depth, depth registered onto colour (blended)
    plots/*                               commanded velocity, IMU yaw rate, runtime, localisation quality
    log/*                                 INVALID fixes and stops as text

A path that grows for an hour is not logged again in full at every scan (that grows the file
with the square of the drive). It is cut into pieces of TRAJECTORY_CHUNK points; only the piece
that is growing is logged again, and the finished ones stay visible because Rerun shows the
latest value of every entity at the time cursor.

Colours are chosen here, explicitly; no navy blue (project rule). Ring colours skip the blue
and blue-violet hues altogether.

Fails when: rerun-sdk is not installed (Viewer(...) with a file or spawn raises ImportError;
Viewer.off() still works); the native viewer cannot open a window (no display: use spawn=False
and open the .rrd elsewhere with `rerun file.rrd`); the .rrd is opened with a much older or newer
Rerun than the one that wrote it.
"""
from __future__ import annotations

import colorsys
import math
import sys
from pathlib import Path
from typing import Iterable

import numpy as np

RERUN_VERSION = "0.44.0"          # the rerun-sdk this module was written and tested against
TIMELINE = "sensor_time"

# --- what is drawn, and how big ---------------------------------------------------------------
RINGS = 32                         # Helios-32 has 32 rings; more rings repeat the palette
SCAN_RADIUS_M = 0.03
MAP_RADIUS_M = 0.015
MAP_MAX_POINTS = 2_000_000         # a larger map is thinned for the view only. CONFIRM: the organisers' map has 477 k
SCAN_MAX_POINTS = 12_000           # per layer; a Helios-32 scan has about 40 k, every third or fourth point is kept. CONFIRM: 0.3 MB per scan in the .rrd, fans still whole
RAYS = 360                         # lines from the sensor origin per scan. CONFIRM: enough to see the fans, few enough not to hide the points
TRAJECTORY_CHUNK = 200             # points per logged piece of a path (see the module docstring)
TRAJECTORY_STEP_M = 0.005          # a new path point only after this much motion (a standing robot adds nothing)
FLOOR_Z = 0.03                     # paths, plan and zones are drawn this high above the floor so the grid does not hide them
GRID_Z = 0.0
FRUSTUM_M = 0.6                    # length of the camera frustum. CONFIRM: only for looks
CAMERA_HFOV_DEG = 90.0             # D457 RGB (organisers' sheet); only used when no intrinsics are given
DEPTH_PANEL_STRIDE = 2             # the raw depth panel shows every second pixel: 0.2 MB instead of 0.8 MB per frame. CONFIRM
JPEG_QUALITY = 85                  # colour images are stored as JPEG: 0.1 MB instead of 2.7 MB per 1280 x 720 frame
DEPTH_MAX_M = 6.0                  # colour scale of the depth panels. CONFIRM: the D457 is noisy beyond this anyway
LADDER_HALF_SIZE_M = (0.35, 0.35, 1.0)   # box drawn for a ladder track. CONFIRM: stepladders on the course are about 2 m high
STOP_MARK_Z = 1.2                  # height of the reason text of a stop

# Where things sit on the robot, in the LiDAR frame (x forward, y left, z up).
# Camera: the starting guess of CLAUDE.md (tape measure on photos), identity rotation from the
# LiDAR axes to the camera axes. CONFIRM: refine by overlaying LiDAR points on the image.
CAMERA_IN_LIDAR_XYZ_M = (0.08, 0.0, 0.065)
# Body box of the B2 (about 1.1 x 0.45 m, sensor head 0.34 m ahead of the body centre as in
# sim/scene.py; body centre about 0.25 m below the LiDAR). CONFIRM: drawn only, nothing reads it.
BODY_CENTRE_IN_LIDAR_M = (-0.34, 0.0, -0.25)
BODY_HALF_SIZE_M = (0.55, 0.23, 0.13)

# Colours, RGB 0..255. No navy blue.
ORANGE = (255, 140, 0)             # estimated path
GREEN = (40, 180, 80)              # true path, verdict OK, free stop zone
RED = (225, 40, 40)                # verdict NOT_OK, blocked stop zone, stops, INVALID
AMBER = (245, 175, 0)              # verdict PLEASE_CHECK
GREY = (160, 160, 160)             # verdict not decided yet
WHITE = (235, 235, 235)            # deskewed scan
MAGENTA = (230, 60, 200)           # planned path
CYAN = (0, 200, 210)               # waypoints, camera frustum
YELLOW = (250, 220, 40)            # current goal
BODY = (200, 200, 200)
VERDICT_COLOURS = {"OK": GREEN, "NOT_OK": RED, "PLEASE_CHECK": AMBER, None: GREY}


def ring_colours(n: int = RINGS) -> np.ndarray:
    """(n, 3) uint8, one colour per ring. Neighbouring rings get very different hues (golden-ratio
    steps), so the fans can be told apart; hues 0.55 to 0.80 (blue and blue-violet) are left out."""
    out = np.zeros((n, 3), np.uint8)
    for k in range(n):
        h = ((k * 0.6180339887) % 1.0) * 0.75
        h = h + 0.25 if h >= 0.55 else h
        out[k] = [round(255 * c) for c in colorsys.hsv_to_rgb(h, 0.85, 1.0)]
    return out


RING_COLOURS = ring_colours()


def camera_in_lidar(xyz_m=CAMERA_IN_LIDAR_XYZ_M, pitch_down_deg: float = 0.0) -> np.ndarray:
    """4 x 4 pose of the colour camera's optical frame (x right, y down, z forward) in the LiDAR
    frame (x forward, y left, z up), for a camera that looks along the LiDAR's x axis, tilted
    down by `pitch_down_deg`."""
    to_optical = np.array([[0.0, 0.0, 1.0], [-1.0, 0.0, 0.0], [0.0, -1.0, 0.0]])    # columns: optical x, y, z in LiDAR axes
    p = math.radians(pitch_down_deg)
    pitch = np.array([[math.cos(p), 0.0, math.sin(p)], [0.0, 1.0, 0.0], [-math.sin(p), 0.0, math.cos(p)]])
    T = np.eye(4)
    T[:3, :3] = pitch @ to_optical
    T[:3, 3] = xyz_m
    return T


def map_from_world(true_xy_yaw_at_map_start: tuple[float, float, float]) -> np.ndarray:
    """3 x 3 planar transform world -> map, simulation only. The map frame starts under the LiDAR
    at the first scan of the drive it was built from, x along the LiDAR's heading then
    (ssp/mapping.py), so the TRUE LiDAR pose at that moment fixes it exactly. Nothing is fitted:
    the map's own drift stays visible as a gap between the two paths."""
    x, y, yaw = true_xy_yaw_at_map_start
    c, s = math.cos(yaw), math.sin(yaw)
    world_T_map = np.array([[c, -s, x], [s, c, y], [0.0, 0.0, 1.0]])
    return np.linalg.inv(world_T_map)


def true_poses(path: str | Path) -> np.ndarray | None:
    """poses.csv of a simulated recording (sim/recorder.py): (N, 4) stamp, x, y, yaw of the true
    LiDAR pose at the start of each scan, world frame. None if the file is not there."""
    import csv
    path = Path(path)
    if not path.is_file():
        return None
    with open(path, encoding="utf-8") as f:
        rows = [(float(r["stamp"]), float(r["x"]), float(r["y"]), float(r["yaw"])) for r in csv.DictReader(f)]
    return np.array(rows).reshape(-1, 4) if rows else None


def true_at(truth: np.ndarray, stamp: float) -> tuple[float, float, float] | None:
    """The true (x, y, yaw) at a time, linear between the rows of `true_poses`; None outside them."""
    if truth is None or not len(truth) or not truth[0, 0] - 1e-6 <= stamp <= truth[-1, 0] + 0.2:
        return None
    t = truth[:, 0]
    yaw = np.unwrap(truth[:, 3])
    return float(np.interp(stamp, t, truth[:, 1])), float(np.interp(stamp, t, truth[:, 2])), float(np.interp(stamp, t, yaw))


def _pose(T) -> np.ndarray:
    T = np.array(T, float)               # a copy: the caller's array is never touched
    if T.shape != (4, 4):
        raise ValueError(f"a pose must be 4 x 4, got {T.shape}")
    return T


def _points(xyz) -> np.ndarray:
    """(N, 3) float32 copy without non-finite rows."""
    a = np.array(xyz, np.float32).reshape(-1, 3)
    return a[np.isfinite(a).all(axis=1)]


def _xy(p) -> tuple[float, float]:
    return float(p[0]), float(p[1])


def _k_matrix(k) -> np.ndarray:
    k = np.array(k, float)
    if k.shape == (3, 3):
        return k
    fx, fy, cx, cy = k.ravel()[:4]
    return np.array([[fx, 0.0, cx], [0.0, fy, cy], [0.0, 0.0, 1.0]])


def _box(b) -> tuple[list[float], str]:
    """A detector box (ssp.detector.Detection, or x0 y0 x1 y1 [conf]) -> (xyxy, label)."""
    if hasattr(b, "box"):
        conf = getattr(b, "conf", None)
        return [float(v) for v in b.box], f"ladder {conf:.2f}" if conf is not None else "ladder"
    v = [float(x) for x in b]
    return v[:4], f"ladder {v[4]:.2f}" if len(v) > 4 else "ladder"


def height_colours(z: np.ndarray, top_m: float = 2.5) -> np.ndarray:
    """Grey from dark (floor) to light (top_m and above): the map stays in the background and the
    coloured scan stands out against it."""
    f = np.clip(np.asarray(z, np.float32) / top_m, 0.0, 1.0)
    g = (50 + 100 * f).astype(np.uint8)
    return np.stack([g, g, g], axis=1)


def depth_overlay(colour: np.ndarray, depth_m: np.ndarray, max_m: float = DEPTH_MAX_M) -> np.ndarray:
    """Colour image with the depth registered onto it blended in (inferno colour scale, half
    transparent); pixels without depth keep their colour. Shows at a glance whether depth and
    colour edges coincide. Returns a new RGB uint8 image."""
    import cv2
    rgb = np.asarray(colour, np.uint8)
    d = np.asarray(depth_m, np.float32)
    if d.shape[:2] != rgb.shape[:2]:
        d = cv2.resize(d, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_NEAREST)
    scaled = cv2.convertScaleAbs(d, alpha=255.0 / max_m)                   # saturates at 255
    heat = cv2.cvtColor(cv2.applyColorMap(scaled, cv2.COLORMAP_INFERNO), cv2.COLOR_BGR2RGB)
    blend = cv2.addWeighted(rgb, 0.5, heat, 0.5, 0.0)
    out = rgb.copy()
    cv2.copyTo(blend, (d > 0).astype(np.uint8), out)
    return out


def layout():
    """The default arrangement: the 3D view on the left; on the right the camera panels above
    and the time plots and the text log below."""
    import rerun.blueprint as rrb
    view3d = rrb.Spatial3DView(origin="world", name="3D, map frame", contents=["world/**"],
                               background=(30, 30, 30), line_grid=rrb.LineGrid3D(visible=True, spacing=1.0))
    cameras = rrb.Horizontal(
        rrb.Spatial2DView(origin="world/camera/image", name="colour + detector boxes"),
        rrb.Spatial2DView(origin="images/depth", name="depth"),
        rrb.Spatial2DView(origin="images/depth_on_colour", name="depth registered onto colour"))
    plots = rrb.Grid(
        rrb.TimeSeriesView(origin="plots/command", name="commanded velocity (m/s, rad/s)"),
        rrb.TimeSeriesView(origin="plots/imu", name="IMU yaw rate (rad/s)"),
        rrb.TimeSeriesView(origin="plots/runtime_ms", name="runtime (ms)"),
        rrb.TimeSeriesView(origin="plots/quality", name="localisation: inlier share, valid (1) / INVALID (0)"),
        rrb.TimeSeriesView(origin="plots/residual_cm", name="localisation: mean residual (cm)"),
        rrb.TextLogView(origin="log", name="log"),
        grid_columns=2)
    return rrb.Blueprint(rrb.Horizontal(view3d, rrb.Vertical(cameras, plots, row_shares=[2, 3]), column_shares=[3, 2]),
                         rrb.TimePanel(timeline=TIMELINE), collapse_panels=True)


class Viewer:
    """See the module docstring. rrd: file to save to (None: no file). spawn: open the native
    viewer. Both off: a no-op object. scan_points: points per scan layer that are logged."""

    def __init__(self, rrd: str | Path | None = None, spawn: bool = False, name: str = "ssp", scan_points: int = SCAN_MAX_POINTS):
        self.scan_points = max(1, int(scan_points))      # per scan layer; fewer for long runs (the file grows by about 26 bytes per point)
        self.enabled = bool(rrd) or bool(spawn)
        self.rrd = Path(rrd) if rrd else None
        self._rec = None
        self._time_kind: str | None = None
        self._map_logged = False
        self._styled: set[str] = set()
        self._traj: dict[str, list] = {}
        self._traj_chunk: dict[str, int] = {}
        self._stops = 0
        self._body_logged = False
        self._camera_in_lidar: np.ndarray | None = None
        self._imu_in_lidar: np.ndarray | None = None
        self._lidar_pose: np.ndarray | None = None
        self._k: np.ndarray | None = None
        self._k_size: tuple[int, int] | None = None
        self._rings_logged = False
        if not self.enabled:
            return
        import rerun as rr
        self._rr = rr
        rec = rr.RecordingStream(name)
        blueprint = layout()
        if spawn:
            exe = Path(sys.executable).with_name("rerun")         # the venv's viewer, also when the venv is not on PATH
            rr.spawn(connect=False, executable_path=str(exe) if exe.is_file() else None, recording=rec)
        sinks = ([rr.GrpcSink()] if spawn else []) + ([rr.FileSink(str(self.rrd))] if self.rrd else [])
        if self.rrd:
            self.rrd.parent.mkdir(parents=True, exist_ok=True)
        rec.set_sinks(*sinks, default_blueprint=blueprint)
        rec.set_log_tick_enabled(False)          # only sensor time: the view of a replay must not depend on how fast it ran
        rec.set_log_time_enabled(False)
        rec.log("world", rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
        self._rec = rec

    @classmethod
    def off(cls) -> "Viewer":
        """A viewer that does nothing and never imports rerun."""
        return cls(None, False)

    def __enter__(self) -> "Viewer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ plumbing
    def _log(self, path: str, *entity, static: bool = False) -> None:
        self._rec.log(path, *entity, static=static)

    def _clear(self, path: str) -> None:
        self._rec.log(path, self._rr.Clear(recursive=False))

    def _transform(self, path: str, T: np.ndarray, axes_m: float | None = None, static: bool = False) -> None:
        rr = self._rr
        parts = [rr.Transform3D(translation=T[:3, 3], mat3x3=T[:3, :3])]
        if axes_m:
            parts.append(rr.TransformAxes3D(axes_m))
        self._log(path, *parts, static=static)

    def _scalar(self, path: str, value: float, name: str, colour) -> None:
        if not math.isfinite(value):
            return
        rr = self._rr
        if path not in self._styled:
            self._log(path, rr.SeriesLines(colors=[colour], names=[name], widths=[1.5]), static=True)
            self._styled.add(path)
        self._log(path, rr.Scalars([float(value)]))

    # ------------------------------------------------------------------ time
    def at(self, stamp: float) -> None:
        """Sensor time in seconds for everything logged next. Large values (after 1973) are taken
        as wall-clock time stamps, small ones (a simulator starting at 0) as durations."""
        if not self.enabled:
            return
        stamp = float(stamp)
        if self._time_kind is None:
            self._time_kind = "timestamp" if stamp > 1e8 else "duration"
        self._rec.set_time(TIMELINE, **{self._time_kind: stamp})

    # ------------------------------------------------------------------ 3D
    def static_map(self, points, grid=None) -> None:
        """(N, 3) map points and an ssp.gridmap.GridMap (or None), logged once as static data;
        later calls are ignored."""
        if not self.enabled or self._map_logged:
            return
        rr = self._rr
        pts = _points(points)
        if len(pts) > MAP_MAX_POINTS:
            pts = pts[:: int(math.ceil(len(pts) / MAP_MAX_POINTS))]
        self._log("world/map/points", rr.Points3D(pts, colors=height_colours(pts[:, 2]), radii=MAP_RADIUS_M), static=True)
        if grid is not None:
            from .gridmap import FREE, OCCUPIED
            cells = np.asarray(grid.cells)
            # ROS OccupancyGrid values (0 free, 100 occupied, 255 = -1 unknown). Rerun 0.44 puts the
            # image's FIRST row at the far (+y) edge and `translation` at the lower-left corner, so
            # the rows go from the largest y down (checked on screen with a marked cell).
            data = np.full(cells.shape, 255, np.uint8)
            data[cells == FREE] = 0
            data[cells == OCCUPIED] = 100
            img = np.ascontiguousarray(data.T[::-1])
            self._log("world/map/grid", rr.GridMap(
                data=img.tobytes(), format=rr.components.ImageFormat(width=img.shape[1], height=img.shape[0], color_model="L",
                                                                      channel_datatype="U8"),
                cell_size=float(grid.cell_m), translation=[float(grid.origin[0]), float(grid.origin[1]), GRID_Z],
                colormap=rr.components.Colormap.RvizMap, opacity=0.7), static=True)
        self._map_logged = True

    def scan(self, raw_xyz, rings=None, deskewed_xyz=None, pose=None) -> None:
        """One LiDAR scan. raw_xyz: (N, 3) as measured, LiDAR frame. rings: (N,) ring index per raw
        point, or None (then coloured by elevation in 1 deg steps). deskewed_xyz: (M, 3) the same
        scan unbent to its last point (Localizer.last_frame), or None. pose: 4 x 4 LiDAR pose in
        the map at the scan's last point (None: keep the last one). Both layers are drawn from
        the sensor origin, with a few hundred rays, so the fans and the empty rear sector show.
        Each layer is thinned to `scan_points` (every k-th point in the order given)."""
        if not self.enabled:
            return
        rr = self._rr
        if pose is not None:
            self._lidar_pose = _pose(pose)
            self._transform("world/lidar", self._lidar_pose, 0.4)
        if not self._rings_logged:
            # Ring k is class k: two bytes per point instead of a colour, and "ring k" on hover.
            self._log("world/lidar/scan", rr.AnnotationContext([(k, f"ring {k}", tuple(int(c) for c in RING_COLOURS[k]))
                                                                for k in range(len(RING_COLOURS))]), static=True)
            self._rings_logged = True
        raw = np.array(raw_xyz, np.float32).reshape(-1, 3)
        ok = np.isfinite(raw).all(axis=1)
        pts = raw[ok]
        if rings is not None:
            r = np.asarray(rings).ravel()
            idx = r[ok].astype(np.int64) % len(RING_COLOURS) if len(r) == len(raw) else None
        else:
            idx = None
        if idx is None:
            elevation = np.degrees(np.arctan2(pts[:, 2], np.hypot(pts[:, 0], pts[:, 1])))
            idx = np.round(elevation).astype(np.int64) % len(RING_COLOURS)
        # Every k-th point in firing order: along each ring, so the 32 fans stay whole.
        step = max(1, int(math.ceil(len(pts) / self.scan_points)))
        self._log("world/lidar/scan/raw", rr.Points3D(pts[::step], class_ids=idx[::step].astype(np.uint16), radii=SCAN_RADIUS_M))
        if deskewed_xyz is not None:
            desk = _points(deskewed_xyz)
            step = max(1, int(math.ceil(len(desk) / self.scan_points)))
            self._log("world/lidar/scan/deskewed", rr.Points3D(desk[::step], colors=[WHITE], radii=SCAN_RADIUS_M))
        else:
            self._clear("world/lidar/scan/deskewed")
        if len(pts):
            pick = pts[np.linspace(0, len(pts) - 1, min(RAYS, len(pts))).astype(np.int64)]
            strips = np.stack([np.zeros_like(pick), pick], axis=1)
            self._log("world/lidar/scan/rays", rr.LineStrips3D(strips, colors=[(255, 255, 255, 50)], radii=0.003))

    def robot(self, pose, camera_in_lidar=None, imu_in_lidar=None) -> None:
        """The robot at a LiDAR pose (4 x 4, map frame): body box and axes of the LiDAR, camera
        and IMU frames. camera_in_lidar: 4 x 4 optical frame of the colour camera in the LiDAR
        frame (default: `camera_in_lidar()`, the CLAUDE.md guess). imu_in_lidar: 4 x 4, or None
        (not drawn: the real mounting is unknown)."""
        if not self.enabled:
            return
        rr = self._rr
        self._lidar_pose = _pose(pose)
        self._transform("world/lidar", self._lidar_pose, 0.4)
        if not self._body_logged:
            self._log("world/lidar/body", rr.Boxes3D(centers=[BODY_CENTRE_IN_LIDAR_M], half_sizes=[BODY_HALF_SIZE_M],
                                                     colors=[BODY], labels=["B2"]), static=True)
            self._body_logged = True
        cam = _pose(camera_in_lidar) if camera_in_lidar is not None else camera_in_lidar_default()
        if self._camera_in_lidar is None or not np.allclose(cam, self._camera_in_lidar):
            self._camera_in_lidar = cam
            self._transform("world/lidar/camera", cam, 0.2, static=True)
        if imu_in_lidar is not None:
            imu = _pose(imu_in_lidar)
            if self._imu_in_lidar is None or not np.allclose(imu, self._imu_in_lidar):
                self._imu_in_lidar = imu
                self._transform("world/lidar/imu", imu, 0.2, static=True)

    def trajectory(self, estimated_pose=None, true_xy=None) -> None:
        """Appends to the estimated path (orange, from a 4 x 4 pose) and the true one (green,
        (x, y) in the map frame). Truth is drawn only when given."""
        if not self.enabled:
            return
        if estimated_pose is not None:
            p = _pose(estimated_pose)
            self._append("estimated", float(p[0, 3]), float(p[1, 3]), ORANGE)
        if true_xy is not None:
            x, y = _xy(true_xy)
            self._append("true", x, y, GREEN)

    def _append(self, kind: str, x: float, y: float, colour) -> None:
        if not (math.isfinite(x) and math.isfinite(y)):
            return
        pts = self._traj.setdefault(kind, [])
        if pts and math.hypot(x - pts[-1][0], y - pts[-1][1]) < TRAJECTORY_STEP_M:
            return
        if len(pts) >= TRAJECTORY_CHUNK:
            self._traj_chunk[kind] = self._traj_chunk.get(kind, 0) + 1
            pts[:] = [pts[-1]]                       # the new piece starts where the old one ended
        pts.append((x, y, FLOOR_Z))
        if len(pts) >= 2:
            self._log(f"world/trajectory/{kind}/{self._traj_chunk.get(kind, 0):05d}",
                      self._rr.LineStrips3D([pts], colors=[colour], radii=0.025))

    def quality(self, fix) -> None:
        """An ssp.localize.Fix: inlier share, valid (1) / INVALID (0), mean residual in cm and the
        localiser's runtime in ms as time series; an INVALID fix also as text, in the log and
        above the robot."""
        if not self.enabled:
            return
        rr = self._rr
        self._scalar("plots/quality/inlier_share", float(fix.inlier_share), "inlier share", ORANGE)
        self._scalar("plots/quality/valid", 1.0 if fix.valid else 0.0, "valid", GREEN)
        self._scalar("plots/residual_cm/mean", float(fix.mean_residual_m) * 100.0, "mean residual", AMBER)
        self._scalar("plots/runtime_ms/localiser", float(fix.runtime_ms), "localiser", CYAN)
        if fix.valid:
            self._clear("world/lidar/status")
        else:
            text = f"INVALID: {fix.why}"
            self._log("world/lidar/status", rr.Points3D([[0.0, 0.0, 0.6]], colors=[RED], radii=0.05, labels=[text], show_labels=True))
            self._log("log/localisation", rr.TextLog(text, level="WARN"))

    def runtime(self, name: str, ms: float) -> None:
        """Runtime of any stage in ms (the localiser's comes with `quality`)."""
        if not self.enabled:
            return
        self._scalar(f"plots/runtime_ms/{name}", float(ms), name, MAGENTA if name != "viewer" else GREY)

    def image(self, colour, boxes: Iterable = (), depth=None, depth_registered=None, k=None, camera_pose=None) -> None:
        """colour: RGB (H, W, 3) uint8. boxes: ssp.detector.Detection or (x0, y0, x1, y1[, conf]) in
        colour pixels. depth: metres in the depth sensor's own grid (0 = none). depth_registered:
        metres in the colour image's grid, shown blended onto the colour image. k: (fx, fy, cx, cy)
        or 3 x 3 of the colour camera: draws the frustum in 3D. camera_pose: 4 x 4 optical frame of
        the colour camera in the map (default: the last robot pose times camera_in_lidar)."""
        if not self.enabled:
            return
        rr = self._rr
        rgb = np.asarray(colour)
        if camera_pose is None and self._lidar_pose is not None:
            camera_pose = self._lidar_pose @ (self._camera_in_lidar if self._camera_in_lidar is not None else camera_in_lidar_default())
        if camera_pose is not None:
            self._transform("world/camera", _pose(camera_pose))
        # The pinhole is static (it holds at every time): an image in the 3D view without one is
        # an error in Rerun 0.44, also at times before the first frame. Without k, the last one
        # is kept; without any, one with the D457's 90 deg horizontal field of view is guessed.
        K = _k_matrix(k) if k is not None else self._k
        if K is None:
            f = rgb.shape[1] / 2.0 / math.tan(math.radians(CAMERA_HFOV_DEG) / 2.0)
            K = _k_matrix((f, f, (rgb.shape[1] - 1) / 2.0, (rgb.shape[0] - 1) / 2.0))
        size = (rgb.shape[1], rgb.shape[0])
        if self._k is None or not np.allclose(K, self._k) or size != self._k_size:
            self._k, self._k_size = K, size
            self._log("world/camera/image", rr.Pinhole(image_from_camera=K, resolution=list(size), camera_xyz=rr.ViewCoordinates.RDF,
                                                      image_plane_distance=FRUSTUM_M, color=CYAN), static=True)
        self._log("world/camera/image", rr.Image(np.ascontiguousarray(rgb, np.uint8)).compress(jpeg_quality=JPEG_QUALITY))
        found = [_box(b) for b in boxes]
        if found:
            self._log("world/camera/image/detections", rr.Boxes2D(array=np.array([b for b, _ in found]), array_format=rr.Box2DFormat.XYXY,
                                                                   labels=[t for _, t in found], colors=[AMBER], show_labels=True))
        else:
            self._clear("world/camera/image/detections")
        if depth is not None:
            d = np.asarray(depth, np.float32)[::DEPTH_PANEL_STRIDE, ::DEPTH_PANEL_STRIDE]
            mm = np.round(np.clip(np.nan_to_num(d), 0.0, 65.0) * 1000.0).astype(np.uint16)
            self._log("images/depth", rr.DepthImage(mm, meter=1000.0, colormap=rr.components.Colormap.Inferno,
                                                    depth_range=[0.0, DEPTH_MAX_M * 1000.0]))
        if depth_registered is not None:
            self._log("images/depth_on_colour", rr.Image(depth_overlay(rgb, depth_registered)).compress(jpeg_quality=JPEG_QUALITY))

    def tracks(self, tracks: Iterable[dict]) -> None:
        """Ladder tracks: dicts {id, position (x, y) in the map, verdict or None}. Labelled boxes,
        green OK, amber PLEASE_CHECK, red NOT_OK, grey undecided. Replaces the previous set."""
        if not self.enabled:
            return
        rr = self._rr
        items = [t for t in tracks if t.get("position") is not None]
        if not items:
            self._clear("world/tracks")
            return
        hz = LADDER_HALF_SIZE_M[2]
        verdicts = [t.get("verdict") for t in items]
        self._log("world/tracks", rr.Boxes3D(
            centers=[(*_xy(t["position"]), hz) for t in items], half_sizes=[LADDER_HALF_SIZE_M] * len(items),
            colors=[VERDICT_COLOURS.get(v, GREY) for v in verdicts],
            labels=[f"{t.get('id', '?')}: {v or 'undecided'}" for t, v in zip(items, verdicts)], show_labels=True))

    def plan(self, path=(), waypoints=(), goal=None) -> None:
        """Planned path (polyline of (x, y)), waypoints and the current goal (x, y), map frame.
        Empty arguments remove what was drawn before."""
        if not self.enabled:
            return
        rr = self._rr
        line = [(*_xy(p), FLOOR_Z) for p in path]
        if len(line) >= 2:
            self._log("world/plan/path", rr.LineStrips3D([line], colors=[MAGENTA], radii=0.02))
        else:
            self._clear("world/plan/path")
        wps = [(*_xy(p), FLOOR_Z) for p in waypoints]
        if wps:
            self._log("world/plan/waypoints", rr.Points3D(wps, colors=[CYAN], radii=0.06))
        else:
            self._clear("world/plan/waypoints")
        if goal is not None:
            self._log("world/plan/goal", rr.Points3D([(*_xy(goal), FLOOR_Z)], colors=[YELLOW], radii=0.12, labels=["goal"],
                                                     show_labels=True))
        else:
            self._clear("world/plan/goal")

    def stop_zone(self, corners_xy, blocked: bool) -> None:
        """The zone in front of the robot that must be empty, as a polygon of (x, y) in the map
        frame: red when something is inside, green otherwise."""
        if not self.enabled:
            return
        ring = [(*_xy(p), FLOOR_Z) for p in corners_xy]
        if len(ring) < 2:
            self._clear("world/stop_zone")
            return
        self._log("world/stop_zone", self._rr.LineStrips3D([ring + ring[:1]], colors=[RED if blocked else GREEN], radii=0.02,
                                                           labels=["blocked" if blocked else "clear"]))

    def stop(self, xy, reason: str) -> None:
        """A marker that stays for the rest of the run where the robot stopped, with the reason."""
        if not self.enabled:
            return
        rr = self._rr
        x, y = _xy(xy)
        self._log(f"world/stops/{self._stops:03d}", rr.Points3D([(x, y, STOP_MARK_Z)], colors=[RED], radii=0.08,
                                                               labels=[str(reason)], show_labels=True),
                  rr.LineStrips3D([[(x, y, 0.0), (x, y, STOP_MARK_Z)]], colors=[RED], radii=0.015))
        self._log("log/stops", rr.TextLog(f"stop at ({x:.2f}, {y:.2f}): {reason}", level="INFO"))
        self._stops += 1

    # ------------------------------------------------------------------ plots
    def command(self, vx: float, vy: float, wz: float) -> None:
        """The commanded velocity: forward and sideways in m/s, turn in rad/s."""
        if not self.enabled:
            return
        self._scalar("plots/command/vx", float(vx), "vx (m/s)", ORANGE)
        self._scalar("plots/command/vy", float(vy), "vy (m/s)", GREEN)
        self._scalar("plots/command/wz", float(wz), "yaw rate (rad/s)", MAGENTA)

    def imu(self, yaw_rate: float) -> None:
        """The IMU's turning rate about the vertical (ssp/imu.py), rad/s."""
        if not self.enabled:
            return
        self._scalar("plots/imu/yaw_rate", float(yaw_rate), "yaw rate", CYAN)

    def imu_samples(self, stamps, yaw_rates) -> None:
        """Many IMU samples at once (a replay): one call instead of one per sample at 100 Hz.
        Does not move the time set by `at`."""
        if not self.enabled:
            return
        t = np.array(stamps, np.float64).ravel()
        v = np.array(yaw_rates, np.float64).ravel()
        if not len(t):
            return
        rr = self._rr
        if self._time_kind is None:
            self._time_kind = "timestamp" if t[0] > 1e8 else "duration"
        if "plots/imu/yaw_rate" not in self._styled:
            self._log("plots/imu/yaw_rate", rr.SeriesLines(colors=[CYAN], names=["yaw rate"], widths=[1.5]), static=True)
            self._styled.add("plots/imu/yaw_rate")
        self._rec.send_columns("plots/imu/yaw_rate", indexes=[rr.TimeColumn(TIMELINE, **{self._time_kind: t})],
                               columns=rr.Scalars.columns(scalars=v))

    def close(self) -> None:
        """Writes everything out and closes the file and the connection. Safe to call twice."""
        if self._rec is None:
            return
        rec, self._rec, self.enabled = self._rec, None, False
        rec.flush(timeout_sec=60.0)
        rec.disconnect()


def camera_in_lidar_default() -> np.ndarray:
    return camera_in_lidar()


class PatrolView:
    """Feeds a Viewer from a running patrol (ssp/mission.py): give `tick` to the mission as
    `on_tick` and `frame` as `on_frame`. It reads the mission's state and changes nothing in it
    (it does not even ask the pipeline for its confirmed tracks, because that merges tracks).

    rings: callable -> the ring of every point of the last scan, or None. truth: callable -> the
    true (x, y) of the LiDAR in the map frame, or None (it exists in simulation only).
    scan_every: the scan of every N-th tick is logged; everything else every tick."""

    def __init__(self, viewer: "Viewer", rings=None, truth=None, scan_every: int = 1, camera: np.ndarray | None = None):
        self.viewer, self.rings, self.truth, self.scan_every = viewer, rings, truth, max(1, int(scan_every))
        self.camera = camera_in_lidar() if camera is None else np.asarray(camera, float)
        self._ticks = self._events = 0
        self._drawn: tuple | None = None
        self._route: list[tuple[float, float]] = []

    def start(self, built, route) -> None:
        """Once: the map (ssp.mapping.Map) and the taught waypoints."""
        self.viewer.static_map(built.points, built.grid)
        self._route = [(float(p[0]), float(p[1])) for p in route]

    def tick(self, mission, cmd) -> None:
        v, fix = self.viewer, mission.fix
        if not v.enabled or fix is None:
            return
        v.at(fix.stamp)
        if self._ticks % self.scan_every == 0 and mission.scan is not None:
            v.scan(mission.scan, self.rings() if self.rings is not None else None, getattr(mission.localizer, "last_frame", None), fix.pose)
        self._ticks += 1
        v.robot(fix.pose, self.camera)
        v.trajectory(fix.pose if fix.valid else None, self.truth() if self.truth is not None else None)
        v.quality(fix)
        v.command(cmd.vx, cmd.vy, cmd.wz)
        turned = mission.imu.yaw_change(mission.now - 0.1, mission.now) if mission.imu is not None else None
        if turned is not None:
            v.imu(turned / 0.1)
        goal = mission.goal
        drawn = (None if goal is None else (goal.x, goal.y), tuple(mission.path))
        if drawn != self._drawn:
            self._drawn = drawn
            v.plan(path=list(mission.path), waypoints=self._route, goal=drawn[0])
        zone = mission.follower.zone
        if zone is not None and mission.lidar_pose is not None:
            x, y, yaw = mission.lidar_pose
            c, s = math.cos(yaw), math.sin(yaw)
            v.stop_zone(np.column_stack([x + c * zone[:, 0] - s * zone[:, 1], y + s * zone[:, 0] + c * zone[:, 1]]), cmd.stop == "obstacle")
        for e in mission.events[self._events:]:
            if math.isfinite(e["x"]) and math.isfinite(e["y"]):
                v.stop((e["x"], e["y"]), f"{e['kind']}: {e['detail']}")
        self._events = len(mission.events)
        if self._ticks % 20 == 0:
            seen = [t for t in mission.patrol.tracker.tracks if len(t.sightings) >= 3 and any(s.position for s in t.sightings)]
            v.tracks([{"id": t.track_id, "position": t.position, "verdict": None} for t in seen])

    def frame(self, mission, obs, sightings) -> None:
        v = self.viewer
        if not v.enabled:
            return
        v.at(obs.stamp)
        pose = mission.fix.pose @ self.camera if mission.fix is not None else None
        v.image(obs.colour, [s.box for s in sightings], None, obs.depth, obs.colour_k, pose)

    def verdicts(self, records) -> None:
        """At the end: the ladders as the protocol has them, with their verdicts."""
        self.viewer.tracks([{"id": r.ladder_id, "position": r.position_map, "verdict": r.verdict} for r in records if r.position_map])

