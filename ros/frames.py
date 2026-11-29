"""The robot's frames as one tree, and what RViz draws on it. No ROS import here (ros/frames_node.py publishes).

    map -> base_link                      ros/localize_node.py, every valid fix (2D: x, y, heading)
           base_link -> lidar_link        static: the LiDAR ahead of the body centre and above the floor
                        lidar_link -> head_link     static: the camera's root frame; the camera's own
                                                    inner frames hang under head_link (the driver's /tf_static)
           base_link -> imu_link          static: identity. The IMU's mounting is NOT known. CONFIRM

base_link is the body centre on the floor, x forward, y left, z up (REP 103), as the localiser
publishes it. Before 29 Nov the localiser also published map -> lidar_link beside map -> base_link, the
bags' /tf_static only has the camera's inner frames, and the Xsens driver publishes world -> imu_link
on /tf: four trees that nothing connected.

The driver's `world` frame is not attached anywhere on purpose: it is the IMU's own idea of north
and level, it has no position, and with base_link -> imu_link from here imu_link would have two
parents. How to keep the two apart on the robot: HANDOVER.md, "One TF tree".

Numbers: LiDAR optical centre 0.721 m above the floor (median 0.718 m seen in the map of the bag
all_20261128_214907); colour camera 0.08 m ahead, 0.012 m to the right and 0.05 m above the LiDAR,
same heading, level (tape measure on photos, CONFIRM); LiDAR 0.34 m ahead of the body centre
(config/nav.b2.yaml, robot: lidar_forward_m, CONFIRM); outline 1.10 x 0.45 m (Unitree's data sheet).
"""
from __future__ import annotations

from dataclasses import dataclass

VERDICT_COLOURS = {"OK": (0.15, 0.65, 0.25), "PLEASE_CHECK": (0.95, 0.65, 0.05), "NOT_OK": (0.85, 0.10, 0.10)}   # r, g, b
UNKNOWN_COLOUR = (0.5, 0.5, 0.5)


@dataclass
class FramesConfig:
    """Section `frames:` of the settings file (config/nav.b2.yaml)."""
    base_frame: str = "base_link"
    lidar_frame: str = "lidar_link"
    head_frame: str = "head_link"            # root of the camera's frames in the driver's /tf_static
    imu_frame: str = "imu_link"
    lidar_forward_m: float = 0.34            # LiDAR ahead of the body centre. CONFIRM
    lidar_height_m: float = 0.721            # LiDAR optical centre above the floor
    camera_ahead_m: float = 0.08             # colour camera relative to the LiDAR. CONFIRM (tape measure on photos)
    camera_left_m: float = -0.012
    camera_up_m: float = 0.05
    imu_xyz: tuple = (0.0, 0.0, 0.0)         # IMU in base_link: NOT known, identity. CONFIRM
    body_length_m: float = 1.10              # outline drawn in RViz
    body_width_m: float = 0.45


def static_transforms(c: FramesConfig) -> list[tuple[str, str, tuple[float, float, float]]]:
    """(parent, child, (x, y, z)) of the fixed part of the tree; every rotation is identity."""
    return [(c.base_frame, c.lidar_frame, (c.lidar_forward_m, 0.0, c.lidar_height_m)),
            (c.lidar_frame, c.head_frame, (c.camera_ahead_m, c.camera_left_m, c.camera_up_m)),
            (c.base_frame, c.imu_frame, tuple(float(v) for v in c.imu_xyz))]


def footprint(c: FramesConfig) -> list[tuple[float, float]]:
    """The body's outline on the floor, corners in base_link."""
    l, w = c.body_length_m / 2.0, c.body_width_m / 2.0
    return [(l, w), (l, -w), (-l, -w), (-l, w)]


def one_tree(edges: list[tuple[str, str]], root: str) -> list[str]:
    """What is wrong with a set of (parent, child) edges as ONE tree under `root`: an empty list if
    nothing is. Used on our own edges in the tests and on what tf2 reports from a replay."""
    problems, parent = [], {}
    for p, ch in edges:
        if ch in parent and parent[ch] != p:
            problems.append(f"{ch} has two parents: {parent[ch]} and {p}")
        parent[ch] = p
    frames = set(parent) | set(parent.values())
    for f in sorted(frames):
        seen, at = set(), f
        while at in parent and at not in seen:
            seen.add(at)
            at = parent[at]
        if at in seen:
            problems.append(f"{f} is in a loop")
        elif at != root:
            problems.append(f"{f} is not connected to {root} (its tree ends at {at})")
    return problems


def ladder_markers(records: list[dict]) -> list[dict]:
    """One entry per ladder record that has a position: where, what to write next to it, which colour."""
    out = []
    for r in records:
        pos = r.get("position_map")
        if not pos:
            continue
        verdict = r.get("verdict") or "?"
        out.append({"x": float(pos[0]), "y": float(pos[1]), "text": f"{r.get('ladder_id', '?')}  {verdict}",
                    "rgb": VERDICT_COLOURS.get(verdict, UNKNOWN_COLOUR)})
    return out
