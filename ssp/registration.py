"""Register a depth image to the colour image.

The D457 on the robot publishes depth and colour as two separate images: different sizes,
different intrinsics, and the two sensors sit 59 mm apart. A box or a mask found in the colour
image therefore cannot be used on the depth image directly. `register_depth` produces a depth
image in the colour camera's pixel grid.

Three steps, for every valid depth pixel (u, v) with depth z:

1. Back-project with the depth intrinsics. The pixel and its depth give a 3D point in the
   depth camera's frame:   X = (u - cx_d) z / fx_d,  Y = (v - cy_d) z / fy_d,  Z = z.
2. Transform into the colour camera's frame with the extrinsic:   p_c = R p_d + t.
   (Here t is about (-0.059, 0, 0) m: the colour sensor sits 59 mm to the right of the depth
   sensor, so every point moves 59 mm to the left in the colour frame.)
3. Project with the colour intrinsics (and the colour lens distortion, because the colour image
   is not rectified):   u' = fx_c x' + cx_c,  v' = fy_c y' + cy_c  with (x', y') the distorted
   normalised coordinates of (X_c / Z_c, Y_c / Z_c). The value written is Z_c.

Where several points land on one colour pixel the nearest one wins (z-buffer): a far wall must
not overwrite the ladder rail in front of it.

Limits: the depth image has fewer pixels than the colour image, so each depth pixel is written
as a small block (`splat`) to avoid a grid of holes. Next to a depth edge the foreground hides
background that the colour camera does see (occlusion): those colour pixels get no depth or the
foreground's depth. The shift between the two images is fx_c * 0.059 / z pixels (38 px at 1 m,
13 px at 3 m), so an error in z near an edge moves the edge by a few pixels.
"""
from __future__ import annotations

import numpy as np


def distort_plumb_bob(x: np.ndarray, y: np.ndarray, d) -> tuple[np.ndarray, np.ndarray]:
    """Normalised image coordinates -> distorted ones, OpenCV / ROS `plumb_bob` (k1 k2 p1 p2 k3)."""
    k1, k2, p1, p2, k3 = (list(d) + [0.0] * 5)[:5]
    r2 = x * x + y * y
    radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
    return (x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x),
            y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y)


def register_depth(depth_m: np.ndarray, depth_k: tuple[float, float, float, float],
                   colour_k: tuple[float, float, float, float], colour_size: tuple[int, int],
                   T_colour_depth: np.ndarray, colour_distortion=None, splat: int | None = None) -> np.ndarray:
    """Depth image (metres, 0 = invalid, depth camera's grid) -> depth in the colour camera's grid.

    depth_k, colour_k   (fx, fy, cx, cy)
    colour_size         (width, height)
    T_colour_depth      4x4, p_colour = T @ p_depth, optical frames (x right, y down, z forward)
    colour_distortion   plumb_bob coefficients of the colour image, or None if it is rectified
    splat               block size written per depth pixel; default: the size ratio, rounded up
    Returns float32 (height, width) in metres, 0 where no depth point landed.
    """
    fx_d, fy_d, cx_d, cy_d = depth_k
    fx_c, fy_c, cx_c, cy_c = colour_k
    width, height = colour_size
    if splat is None:
        splat = max(1, int(np.ceil(max(width / depth_m.shape[1], height / depth_m.shape[0]))))

    v, u = np.nonzero(depth_m > 0)
    z = depth_m[v, u].astype(np.float64)
    pts = np.stack([(u - cx_d) * z / fx_d, (v - cy_d) * z / fy_d, z], axis=1)          # step 1
    pts = pts @ np.asarray(T_colour_depth)[:3, :3].T + np.asarray(T_colour_depth)[:3, 3]   # step 2
    front = pts[:, 2] > 1e-6
    pts = pts[front]
    x, y = pts[:, 0] / pts[:, 2], pts[:, 1] / pts[:, 2]
    if colour_distortion is not None and len(colour_distortion):
        x, y = distort_plumb_bob(x, y, colour_distortion)
    uc = fx_c * x + cx_c                                                               # step 3
    vc = fy_c * y + cy_c

    # Each depth pixel is written as a splat x splat block; np.minimum.at keeps the nearest value
    # where blocks from different points overlap (a plain assignment would keep the last write).
    u0 = np.floor(uc - (splat - 1) / 2.0 + 0.5).astype(np.int64)
    v0 = np.floor(vc - (splat - 1) / 2.0 + 0.5).astype(np.int64)
    zc = pts[:, 2].astype(np.float32)
    best = np.full((height, width), np.inf, np.float32)
    for dv in range(splat):
        for du in range(splat):
            uu, vv = u0 + du, v0 + dv
            ok = (uu >= 0) & (uu < width) & (vv >= 0) & (vv < height)
            np.minimum.at(best, (vv[ok], uu[ok]), zc[ok])
    return np.where(np.isfinite(best), best, 0.0).astype(np.float32)


def depth_edges(depth_m: np.ndarray, jump_m: float = 0.15, hole_border_within_m: float | None = None) -> np.ndarray:
    """Boolean mask of depth discontinuities.

    A pixel is an edge if a valid neighbour is more than `jump_m` away in depth (scaled with
    range: a far surface seen at a slant changes faster per pixel). On the real D457 a thin object
    is usually bordered by a band of invalid pixels (the occlusion shadow) instead of a clean
    jump; with `hole_border_within_m` set, valid pixels nearer than that which touch an invalid
    pixel are edges too."""
    d = depth_m
    valid = d > 0
    edge = np.zeros(d.shape, bool)
    pairs = ((d[:, 1:], d[:, :-1], valid[:, 1:], valid[:, :-1], (slice(None), slice(1, None)), (slice(None), slice(None, -1))),
             (d[1:, :], d[:-1, :], valid[1:, :], valid[:-1, :], (slice(1, None), slice(None)), (slice(None, -1), slice(None))))
    for a, b, va, vb, sa, sb in pairs:
        jump = (np.abs(a - b) > jump_m * np.maximum(1.0, np.minimum(a, b) / 2.0)) & va & vb
        edge[sa] |= jump
        if hole_border_within_m is not None:
            edge[sa] |= va & ~vb & (a < hole_border_within_m)
            edge[sb] |= vb & ~va & (b < hole_border_within_m)
    return edge
