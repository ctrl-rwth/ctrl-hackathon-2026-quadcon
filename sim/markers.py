"""Small markers in the MuJoCo viewer window, for the points of the current LiDAR scan.

    n = draw_points(viewer.user_scn, points_world, colours)      # inside `with viewer.lock():`

The passive viewer (mujoco.viewer.launch_passive) draws, on top of the model, whatever geoms are
in its `user_scn`. Every call replaces them: a sphere per point, at most MAX_MARKERS and never
more than the scene holds (`user_scn.maxgeom`; 100 000 in mujoco 4.0.1). A scan has about 40 000
points, so it is thinned evenly (every k-th point in the order given, so all rings keep points).

Fails when: the viewer was started without a user scene (user_scn is None: nothing is drawn);
the points are not in the world frame (they then float beside the walls they hit).
"""
from __future__ import annotations

import mujoco
import numpy as np

MAX_MARKERS = 1000        # CONFIRM: each marker is one Python call, about 10 us measured (10 ms per scan); enough to see the walls being hit
RADIUS_M = 0.025
_EYE = np.eye(3).ravel()


def draw_points(scn, points_world, colours=None, max_markers: int = MAX_MARKERS, radius_m: float = RADIUS_M) -> int:
    """Replace the user geoms of `scn` with spheres at `points_world` ((N, 3), world frame).
    colours: (N, 3) uint8 RGB per point, or None (magenta). Returns how many were drawn.
    The arrays given are not changed."""
    if scn is None:
        return 0
    pts = np.asarray(points_world, np.float64).reshape(-1, 3)
    n = min(len(pts), int(max_markers), int(scn.maxgeom))
    if n <= 0:
        scn.ngeom = 0
        return 0
    idx = np.linspace(0, len(pts) - 1, n).astype(np.int64)
    if colours is not None:
        rgba = np.concatenate([np.asarray(colours, np.float32).reshape(-1, 3)[idx] / 255.0, np.ones((n, 1), np.float32)], axis=1)
    else:
        rgba = np.tile(np.array([0.9, 0.25, 0.8, 1.0], np.float32), (n, 1))
    size = np.array([radius_m, 0.0, 0.0])
    sphere = int(mujoco.mjtGeom.mjGEOM_SPHERE)
    for i, k in enumerate(idx):
        mujoco.mjv_initGeom(scn.geoms[i], sphere, size, pts[k], _EYE, np.ascontiguousarray(rgba[i]))
    scn.ngeom = n
    return n


def clear(scn) -> None:
    if scn is not None:
        scn.ngeom = 0
