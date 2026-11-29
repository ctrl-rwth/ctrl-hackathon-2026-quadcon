"""The kind of ladder from the LiDAR map: does it lean on something, or does it stand free?

    scans + their poses  ->  points of the whole drive in one frame (scan_map)
    a track              ->  where its top is; is there a vertical surface right behind the top
                             (surface_behind); how large is what stands at its feet (footprint)
    with the depth geometry (ssp.tracker.Track.shape)  ->  leaning | step | stool | unknown (kind)

Why the map and not the camera: the camera sees the ladder from where the robot happens to
stand, and of a two-sided ladder often one half only. The LiDAR map holds what stands around
the ladder from every place the robot was.

The map is in the frame of the poses the patrol uses (odometry/trajectory.csv: one LiDAR pose
per scan), so a track's position can be looked up in it directly. Nothing here knows ROS."""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from .tracker import Track

SURFACE_WITHIN_M = 0.4           # a surface this near behind the ladder's top is what it leans on. CONFIRM
SURFACE_BESIDE_M = (0.35, 1.2)   # looked for beside the ladder, not through it: the ladder's own points do not count. CONFIRM
SURFACE_MIN_CELLS = 25           # occupied 5 cm cells that make a surface. CONFIRM
SURFACE_MIN_HEIGHT_M = 0.5       # and it must be at least this tall: a wall, not a box. CONFIRM
STEP_FOOTPRINT_M = 0.4           # free-standing and at least this deep at the feet: two-sided. CONFIRM
# The feet are looked for this far around the track's position, which is the foot of the half that
# was seen: the far feet of a two-sided ladder stand 1.2 to 1.4 m behind it (conferenceRoomNew). CONFIRM
FOOT_RADIUS_M = 1.5
FOOT_BAND_M = (0.10, 0.45)       # heights that count as "at the feet"
VOXEL_M = 0.05


def scan_map(folder: str | Path, every: int = 1, max_range_m: float = 12.0) -> np.ndarray | None:
    """All scans of an extracted bag in the frame of odometry/trajectory.csv, thinned to one
    point per 5 cm cell. Columns x, y, height above the floor. None if the folder has no
    trajectory or no scans.

    The floor is the most frequent height below the LiDAR (the scans see a lot of floor); it
    is assumed level over the whole drive. Fails when the drive goes over a step or a ramp."""
    folder = Path(folder)
    traj, clouds = folder / "odometry" / "trajectory.csv", folder / "clouds.csv"
    if not traj.is_file() or not clouds.is_file():
        return None
    with open(traj, encoding="utf-8") as f:
        poses = {r["stamp"]: np.array([[float(r[f"T{i}{j}"]) for j in range(4)] for i in range(3)]) for r in csv.DictReader(f)}
    with open(clouds, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    parts = []
    for r in rows[::max(1, every)]:
        T = poses.get(r["stamp"])
        path = folder / "cloud" / f"{r['cloud']}.npy"
        if T is None or not path.is_file():
            continue
        a = np.load(path)
        p = (np.stack([a["x"], a["y"], a["z"]], axis=1) if a.dtype.names else a[:, :3]).astype(float)
        p = p[np.isfinite(p).all(axis=1)]
        p = p[(np.linalg.norm(p, axis=1) > 0.4) & (np.linalg.norm(p, axis=1) < max_range_m)]
        parts.append(p @ T[:, :3].T + T[:, 3])
    if not parts:
        return None
    points = np.vstack(parts)
    cells = np.unique(np.floor(points / VOXEL_M).astype(np.int32), axis=0)
    points = (cells + 0.5) * VOXEL_M
    below = points[:, 2][(points[:, 2] > -1.6) & (points[:, 2] < -0.3)]
    if len(below) < 100:
        return None
    counts, edges = np.histogram(below, bins=np.arange(-1.6, -0.28, 0.02))
    floor_z = float(edges[int(np.argmax(counts))] + 0.01)
    points[:, 2] -= floor_z
    return points


def top_of(track: Track) -> tuple[np.ndarray, np.ndarray, float] | None:
    """(top position in the map, unit direction from the robot to the ladder, top height), the
    median over the views that measured an angle. The top lies behind the foot by
    height / tan(angle), seen from where the robot stood."""
    tops, dirs, heights = [], [], []
    for s in track.sightings:
        m = s.measurement
        if (m is None or not m.valid or m.angle_deg is None or m.top_height_m is None or s.position is None
                or s.robot_xy is None or s.whole is False):
            continue                                        # the ladder is cut off by the picture: where its top is, is not known
        u = np.array(s.position, float) - np.array(s.robot_xy, float)
        n = np.linalg.norm(u)
        if n < 0.3:
            continue
        u /= n
        tops.append(np.array(s.position, float) + u * m.top_height_m / np.tan(np.radians(min(max(m.angle_deg, 30.0), 89.0))))
        dirs.append(u)
        heights.append(m.top_height_m)
    if not tops:
        return None
    u = np.median(np.array(dirs), axis=0)
    return np.median(np.array(tops), axis=0), u / max(np.linalg.norm(u), 1e-9), float(np.median(heights))


def surface_behind(points: np.ndarray, top_xy: np.ndarray, u: np.ndarray) -> tuple[bool | None, str]:
    """Is there a vertical surface within SURFACE_WITHIN_M behind the ladder's top?

    Looked for beside the ladder (SURFACE_BESIDE_M to the left or right of the line of sight),
    because along the line of sight the map holds the ladder itself, and of a two-sided ladder
    its far half. True: enough occupied cells there, over at least SURFACE_MIN_HEIGHT_M of
    height. False: nothing there, but the map has points further on, so the LiDAR saw past the
    ladder. None: nothing there and nothing further on: the map does not reach.
    Fails when: the ladder leans on something narrower than the ladder (a column, a beam, a
    shelf's edge: nothing beside it, so False), and when the track's position is off by more
    than SURFACE_WITHIN_M (the top is then looked for in the wrong place)."""
    side = np.array([-u[1], u[0]])
    rel = points[:, :2] - top_xy
    along, across = rel @ u, np.abs(rel @ side)
    tall = (points[:, 2] > 0.3) & (points[:, 2] < 2.6)
    beside = (across >= SURFACE_BESIDE_M[0]) & (across <= SURFACE_BESIDE_M[1]) & tall
    near = beside & (along >= -0.10) & (along <= SURFACE_WITHIN_M)
    n = int(near.sum())
    span = float(np.ptp(points[near, 2])) if n else 0.0
    if n >= SURFACE_MIN_CELLS and span >= SURFACE_MIN_HEIGHT_M:
        return True, f"a surface {span:.1f} m tall within {SURFACE_WITHIN_M} m behind the top ({n} map cells)"
    beyond = beside & (along > SURFACE_WITHIN_M + 0.2) & (along < 8.0)
    if int(beyond.sum()) >= SURFACE_MIN_CELLS:
        return False, f"nothing behind the top ({n} map cells); the map goes on {float(along[beyond].min()):.1f} m further"
    return None, "the map does not reach behind the top"


def footprint(points: np.ndarray, centre_xy) -> tuple[float | None, str]:
    """How deep is what stands at the track's position: the smaller of the two extents of the
    map points at foot height around it. A leaning ladder's feet are a line (its width, no
    depth); a two-sided ladder's feet are a rectangle."""
    d = np.linalg.norm(points[:, :2] - np.array(centre_xy, float), axis=1)
    feet = points[(d < FOOT_RADIUS_M) & (points[:, 2] > FOOT_BAND_M[0]) & (points[:, 2] < FOOT_BAND_M[1])][:, :2]
    if len(feet) < 8:
        return None, f"{len(feet)} map cells at foot height"
    c = feet.mean(axis=0)
    _, v = np.linalg.eigh(np.cov((feet - c).T))
    a, b = (feet - c) @ v[:, 1], (feet - c) @ v[:, 0]
    minor = float(np.percentile(b, 97.5) - np.percentile(b, 2.5))
    major = float(np.percentile(a, 97.5) - np.percentile(a, 2.5))
    return minor, f"{major:.2f} x {minor:.2f} m at foot height ({len(feet)} map cells)"


def kind(track: Track, points: np.ndarray | None) -> tuple[str, str]:
    """leaning | step | stool | unknown, and why: the depth geometry of the views
    (Track.shape) together with the map.

    map:      a surface behind the top and one rail plane in the views      -> leaning
              free-standing and at least STEP_FOOTPRINT_M deep at the feet  -> step
    together: the same answer, or one of the two has none -> that answer; two different
              answers -> unknown. A stool is a stool by its height in the views that show it
              whole (Track.shape), whatever stands behind it. Views that cut the ladder off say
              nothing about its top: on the bag ladderWithSticker a two-sided ladder whose top was
              outside every picture was called a stool from a visible top of 0.90 m."""
    geo, geo_why = track.shape()
    if geo == "stool" or points is None:
        return geo, geo_why
    ms = [s.measurement for s in track.sightings if s.measurement is not None and s.measurement.valid]
    two_planes = any(m.shape is not None and m.shape.a_frame for m in ms)
    one_plane = not two_planes and any(m.planar for m in ms)
    top = top_of(track)
    from_map, map_why = "unknown", "no view shows the whole ladder with a measured angle"
    if top is not None:
        top_xy, u, _ = top
        behind, map_why = surface_behind(points, top_xy, u)
        if behind and one_plane:
            from_map = "leaning"
        elif behind is False:
            depth, fp_why = footprint(points, track.position)
            map_why += "; " + fp_why
            if depth is not None and depth >= STEP_FOOTPRINT_M:
                from_map = "step"
    if from_map == geo or from_map == "unknown":
        return geo, f"{geo_why}; map: {map_why}"
    if geo == "unknown":
        return from_map, f"map: {map_why}; views: {geo_why}"
    return "unknown", f"the views say {geo} ({geo_why}), the map says {from_map} ({map_why})"
