"""Metric checks from 3D points. numpy only.

Frames: all functions work in whatever frame the points are given in. The
gravity vector must be in the same frame. Angles between vectors do not depend
on the frame, so camera-frame points with camera-IMU gravity are fine.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def backproject(depth_m: np.ndarray, mask: np.ndarray, fx: float, fy: float, cx: float, cy: float,
                z_min: float = 0.3, z_max: float = 8.0) -> np.ndarray:
    """Pixels inside mask with valid depth -> Nx3 points in the camera optical frame.

    X = (u - cx) Z / fx,  Y = (v - cy) Z / fy  (similar triangles).
    depth_m must be aligned to the image the mask was computed on.
    """
    v, u = np.nonzero(mask)
    z = depth_m[v, u].astype(float)
    keep = np.isfinite(z) & (z > z_min) & (z < z_max)
    u, v, z = u[keep], v[keep], z[keep]
    return np.column_stack(((u - cx) * z / fx, (v - cy) * z / fy, z))


def fit_plane_ransac(points: np.ndarray, threshold: float = 0.02, iterations: int = 300,
                     rng: np.random.Generator | None = None) -> tuple[np.ndarray, float, np.ndarray]:
    """Plane n·p + d = 0 with |n| = 1. Returns (n, d, inlier_mask)."""
    rng = rng or np.random.default_rng(0)
    n_pts = len(points)
    if n_pts < 3:
        raise ValueError("need at least 3 points")
    best = np.zeros(n_pts, dtype=bool)
    for _ in range(iterations):
        p = points[rng.choice(n_pts, 3, replace=False)]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        n = n / norm
        inl = np.abs((points - p[0]) @ n) < threshold
        if inl.sum() > best.sum():
            best = inl
    # Least-squares refit on the inliers: normal = direction of smallest spread.
    q = points[best]
    c = q.mean(axis=0)
    _, _, vt = np.linalg.svd(q - c, full_matrices=False)
    n = vt[-1]
    return n, float(-n @ c), best


@dataclass
class AxisFit:
    direction: np.ndarray     # unit vector along the long axis
    centroid: np.ndarray
    length_m: float           # extent of the points along the axis
    ratio: float              # largest / second eigenvalue; high = clearly elongated
    sigma_perp_m: float       # rms distance of points from the axis
    n_points: int


def fit_axis(points: np.ndarray) -> AxisFit:
    """Long axis of an elongated point set by PCA.

    The covariance's largest eigenvector is the direction of largest spread.
    For a ladder (long, narrow) that is the rail direction, as long as the
    visible part is clearly longer than it is wide: check `ratio`.
    """
    if len(points) < 10:
        raise ValueError("need at least 10 points")
    c = points.mean(axis=0)
    cov = np.cov((points - c).T)
    w, v = np.linalg.eigh(cov)             # ascending
    d = v[:, 2]
    s = (points - c) @ d
    perp = (points - c) - np.outer(s, d)
    return AxisFit(direction=d, centroid=c, length_m=float(s.max() - s.min()),
                   ratio=float(w[2] / max(w[1], 1e-12)),
                   sigma_perp_m=float(np.sqrt((perp ** 2).sum(axis=1).mean())), n_points=len(points))


def angle_to_horizontal_deg(direction: np.ndarray, gravity_up: np.ndarray) -> float:
    """alpha = arcsin(|d · g|) for unit d and unit vertical g."""
    d = direction / np.linalg.norm(direction)
    g = gravity_up / np.linalg.norm(gravity_up)
    return float(np.degrees(np.arcsin(np.clip(abs(d @ g), 0.0, 1.0))))


def angle_sigma_deg(fit: AxisFit, systematic_deg: float = 1.5) -> float:
    """Uncertainty of the angle.

    Random part: slope error of a line fitted to N points over length L,
    sigma_theta ≈ (sigma / L) * sqrt(12 / N). Systematic part (gravity
    alignment, extrinsics) is not visible in the data and is added as a floor.
    """
    random_rad = fit.sigma_perp_m / max(fit.length_m, 1e-6) * np.sqrt(12.0 / fit.n_points)
    return float(np.hypot(np.degrees(random_rad), systematic_deg))


@dataclass
class LadderGeometry:
    angle_deg: float
    sigma_deg: float
    fit: AxisFit
    valid: bool
    why_invalid: str = ""


def measure_ladder(points: np.ndarray, gravity_up: np.ndarray, min_ratio: float = 4.0,
                   min_length_m: float = 0.8, plane_threshold: float = 0.03) -> LadderGeometry:
    """Ladder points -> leaning angle. Rejects fits that cannot be trusted."""
    _, _, inl = fit_plane_ransac(points, threshold=plane_threshold)   # drops wall/background points
    fit = fit_axis(points[inl])
    angle = angle_to_horizontal_deg(fit.direction, gravity_up)
    sigma = angle_sigma_deg(fit)
    if fit.ratio < min_ratio:
        return LadderGeometry(angle, sigma, fit, False, f"not elongated enough (eigenvalue ratio {fit.ratio:.1f})")
    if fit.length_m < min_length_m:
        return LadderGeometry(angle, sigma, fit, False, f"visible length only {fit.length_m:.2f} m")
    return LadderGeometry(angle, sigma, fit, True)


def height_above_plane(points: np.ndarray, n: np.ndarray, d: float, up: np.ndarray, percentile: float = 2.0) -> float:
    """Height of the lowest ladder points above the floor plane n·p + d = 0.

    Uses a low percentile instead of the minimum so single outliers do not decide.
    """
    if n @ up < 0:
        n, d = -n, -d
    return float(np.percentile(points @ n + d, percentile))


# ==============================================================================================
# Ladder in a scene: separate it from the floor and the wall before measuring.
#
# The older `measure_ladder` above takes the plane with the most RANSAC inliers. Inside a
# detector's box most points belong to the wall behind the ladder, so that plane is the wall and
# the "ladder" comes out near 90 deg. `measure_scene` removes what is not ladder first:
#
#   1. floor       everything lower than a few centimetres above the floor plane
#   2. walls       near-vertical planes that hold a large share of the remaining points
#   3. background  in every 5 cm slice of height, only the points near the front of that slice
#                  are kept: at each height the ladder is nearer than what is behind it
#   4. clutter     what is left is grouped into connected pieces; the ladder is the nearest
#                  piece that is tall enough
#
# Vertical is the key to step 2: a wall is at 90 deg to the floor, a leaning ladder at 65-75 deg,
# so a plane within a few degrees of vertical is never the ladder. The ladder touches the wall
# only at its top; there the top few centimetres are lost with the wall, which does not matter.
# Step 3 is what works on real data, where the background is a door recess, pipes and noise
# rather than one clean plane. All distances scale with the depth noise at the ladder's range.
# ==============================================================================================

FLOOR_BAND_M = 0.04          # points lower than this above the floor count as floor. CONFIRM
WALL_VERTICAL_TOL = 0.10     # |normal . up| below this = a wall (within 5.7 deg of vertical). CONFIRM
WALL_THRESHOLD_M = 0.05      # distance to the wall plane that still counts as wall. CONFIRM
WALL_MIN_SHARE = 0.20        # a wall holds at least this share of the non-floor points. CONFIRM
VOXEL_M = 0.06               # connected pieces are found on a grid this fine. CONFIRM
SLAB_MIN_AREA_M2 = 0.25      # horizontal area under the ladder that makes it "stands on something". CONFIRM
SLAB_MIN_HEIGHT_M = 0.08     # lower level patches are not trusted either way (EUR pallet: 14.4 cm). CONFIRM
FEET_MAX_BINS = 12           # 4 cm bins across the base: feet fill a few, a pallet's side fills many. CONFIRM
ANGLE_MAX_WIDTH_M = 0.6      # a patch wider than this that is not clearly elongated is not a ladder's shape. CONFIRM
# A ladder is mostly gaps: rails and rungs cover roughly half of its outline in the image. A big
# bag, a column or a board covers all of it. Measured: see `fill` in NIGHT_REPORT.md. CONFIRM
SOLID_FILL = 0.8             # share of the outline covered by points from which it counts as a solid surface
# The points come from the detector's box widened on each side (for the floor next to the feet
# and the wall beside the ladder). The ladder itself is inside the box as the detector drew it:
# a piece with fewer than this share of its points there is something next to the ladder. CONFIRM
CORE_MIN_SHARE = 0.5
SLAB_CELL_M = 0.04
PLANAR_THICKNESS_M = 0.09    # rms thickness below this = one flat ladder (leaning type). CONFIRM
SLICE_M = 0.05               # height slices for the front-of-slice filter
FRONT_MARGIN_M = 0.12        # kept behind the front of a slice, plus twice the depth noise. CONFIRM
MIN_PIECE_HEIGHT_M = 0.5     # a piece shorter than this is not a ladder. CONFIRM
# Beyond this range the simulated D457 misses a pallet under the ladder and reports "on the
# floor" (from 2.2 m at an angle, from 2.6 m head-on), and the angle reads 3-7 deg low. So
# nothing is measured from further away; the robot has to come closer. CONFIRM on real data
MAX_MEASURE_RANGE_M = 2.0
# How well the angle is known apart from the fit itself. 1.5 deg up to 1.5 m, growing by 4 deg
# per metre beyond: simulated errors were 0.2-1 deg at 1.5 m, 2.5 deg at 1.8 m, 3.5 deg at 2.2 m.
# A guess fitted to few cases. CONFIRM with a ladder of known angle
SYSTEMATIC_DEG = 1.5
SYSTEMATIC_DEG_PER_M = 4.0
SYSTEMATIC_FROM_M = 1.5


def d457_depth_sigma(z: np.ndarray | float) -> np.ndarray | float:
    """Depth noise of the robot's D457 at 848 x 480: sigma_z = z^2 * 0.3 px / (431 px * 0.095 m).
    The 0.3 px comes from the floor residuals in the organisers' bag (24 mm at 2 m, 74 mm at 3 m)."""
    return np.square(z) * 0.3 / (431.05 * 0.095)


def fit_vertical_plane(points: np.ndarray, up: np.ndarray, threshold: float = WALL_THRESHOLD_M,
                       iterations: int = 150, rng: np.random.Generator | None = None) -> tuple[np.ndarray, float, np.ndarray] | None:
    """RANSAC for the best plane whose normal is horizontal (a wall). Returns (n, d, inliers) or None.

    A plane through two points that contains the vertical direction is fixed by those two points:
    its normal is perpendicular to `up` and to the line between them. So two points per sample."""
    rng = rng or np.random.default_rng(0)
    n_pts = len(points)
    if n_pts < 50:
        return None
    best, best_n, best_d = None, None, 0.0
    for _ in range(iterations):
        a, b = points[rng.choice(n_pts, 2, replace=False)]
        n = np.cross(up, b - a)
        norm = np.linalg.norm(n)
        if norm < 1e-6:
            continue
        n = n / norm
        inl = np.abs((points - a) @ n) < threshold
        if best is None or inl.sum() > best.sum():
            best, best_n, best_d = inl, n, float(-n @ a)
    if best is None:
        return None
    return best_n, best_d, best


def connected_pieces(points: np.ndarray, voxel: float = VOXEL_M) -> np.ndarray:
    """Label for every point: points whose voxels touch (26-neighbourhood) share a label.
    Labels are ordered by size: 0 is the largest piece."""
    if len(points) == 0:
        return np.zeros(0, np.int64)
    keys = np.floor(points / voxel).astype(np.int64)
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    index = {tuple(k): i for i, k in enumerate(uniq)}
    label = np.full(len(uniq), -1, np.int64)
    offsets = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1) if (i, j, k) != (0, 0, 0)]
    current = 0
    for start in range(len(uniq)):
        if label[start] >= 0:
            continue
        label[start] = current
        stack = [start]
        while stack:
            cx, cy, cz = uniq[stack.pop()]
            for dx, dy, dz in offsets:
                j = index.get((cx + dx, cy + dy, cz + dz))
                if j is not None and label[j] < 0:
                    label[j] = current
                    stack.append(j)
        current += 1
    per_point = label[inverse]
    order = np.argsort(-np.bincount(per_point))
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return rank[per_point]


@dataclass
class SceneMeasurement:
    """What geometry can say about one ladder seen in one frame."""
    valid: bool
    why_invalid: str = ""
    angle_deg: float | None = None           # of the ladder's rails/plane to the horizontal
    sigma_deg: float | None = None
    base_height_m: float | None = None       # feet above the floor; None = could not be seen
    stands_on_slab: bool = False             # a raised horizontal surface (pallet) under the ladder
    planar: bool | None = None               # the kept points lie on one plane (says nothing about the ladder's type)
    thickness_m: float | None = None
    length_m: float | None = None            # visible extent along the long axis
    width_m: float | None = None             # extent along the second axis (across the ladder, or its depth seen from the side)
    top_height_m: float | None = None        # highest ladder point above the floor
    range_m: float | None = None             # median distance of the ladder points from the camera
    foot_xyz: np.ndarray | None = None       # centre of the ladder's lowest part, camera frame
    normal_xyz: np.ndarray | None = None     # normal of the plane through the ladder points, pointing at the camera
    n_points: int = 0
    notes: tuple[str, ...] = ()
    fill: float | None = None                # share of the kept points' outline in the image that they cover (None: not known)
    base_doubt: bool = False                 # something wide or level at the base: this view speaks against "stands on the floor"
    shape: "Shape | None" = None             # what this view says about the kind of ladder (see ladder_shape)


@dataclass
class Shape:
    """What one view says about the kind of ladder. None = this view cannot tell."""
    a_frame: bool | None = None              # two halves that meet at the top, feet on both sides
    why: str = ""
    back_points: int = 0                     # points behind the near half that could be the far half
    back_slope: float | None = None          # how the far half's distance changes with height (m per m; < 0 = leans towards the camera)
    back_gap_m: float | None = None          # distance between the two halves at the floor
    back_meet_m: float | None = None         # height at which the two halves meet
    width_low_m: float | None = None         # sideways extent of the near half in its lowest third
    width_top_m: float | None = None         # and in its highest third
    wall_gap_m: float | None = None          # from the ladder's top to the wall behind it; None = no wall seen


A_BACK_MIN_POINTS = 60           # CONFIRM, all of these: set before any two-sided ladder was measured with them
A_BACK_SLOPE = -0.10             # the far half comes at least this much nearer per metre of height
A_BACK_GAP_M = (0.30, 1.80)      # feet of the two halves this far apart
A_SIDE_WIDTH_M = 0.60            # seen from the side: at least this wide at the bottom ...
A_SIDE_TAPER = 0.60              # ... and at most this share of it at the top
A_MEET_ABOVE_CUT_M = 1.0         # the top is outside the picture: the halves may meet this far above what is seen
LEAN_WALL_GAP_M = 0.35           # a leaning ladder's top is this near the wall it leans on


def ladder_shape(points: np.ndarray, heights: np.ndarray, up: np.ndarray, mask: np.ndarray, wall: np.ndarray,
                 top_cut: bool = False) -> Shape:
    """Two-sided (A-frame) or not, from one view.

    points, heights  everything in the box and its height above the floor
    mask             the points kept as the ladder: of a two-sided ladder the half facing the camera
    wall             the points removed as the wall behind it
    top_cut          the ladder's top is outside the picture: the halves then meet above the
                     highest point seen, by an unknown amount (up to A_MEET_ABOVE_CUT_M is accepted)

    Seen from the front or at an angle, the far half of a two-sided ladder shows through the
    gaps of the near one. Both halves are lines in the vertical plane along the viewing
    direction (distance from the camera against height): the near half goes away with height,
    the far half comes nearer, and they meet at the top. A wall behind a leaning ladder also
    meets it at the top, but it keeps its distance at every height (slope 0), and most of it is
    removed as wall before this is called.
    Seen from the side, the two halves are edge-on: the kept points form a triangle, wide at
    the feet and narrow at the top; a leaning ladder seen from the side is a thin slanted line.
    Fails when: the far half is hidden (a solid thing between the halves, or a view from too
    low), so that a two-sided ladder seen only from the front gives None, never "not two-sided";
    when clutter behind a leaning ladder happens to slope towards the top; and for a
    two-sided ladder that is folded."""
    L, hL = points[mask], heights[mask]
    c = L.mean(axis=0)
    g = c - (c @ up) * up
    g = g / max(np.linalg.norm(g), 1e-9)                   # horizontal, away from the camera
    s = np.cross(up, g)                                    # horizontal, sideways
    top = float(np.percentile(hL, 99.0))
    out = Shape()
    xL, yL = L @ g, L @ s
    low, high = hL < hL.min() + (top - hL.min()) / 3.0, hL > top - (top - hL.min()) / 3.0
    if low.sum() >= 20 and high.sum() >= 20:
        out.width_low_m = float(np.percentile(yL[low], 97.5) - np.percentile(yL[low], 2.5))
        out.width_top_m = float(np.percentile(yL[high], 97.5) - np.percentile(yL[high], 2.5))
    if wall.sum() >= 50:
        out.wall_gap_m = float(np.median(points[wall] @ g) - np.median(xL[hL >= np.percentile(hL, 95.0)]))
    b_f, a_f = np.polyfit(hL, xL, 1)                       # the near half: distance = a_f + b_f * height
    rest = ~mask & ~wall & (heights > 0.10) & (heights < top + 0.05)
    P, hP = points[rest], heights[rest]
    behind = (P @ g) - (a_f + b_f * hP)
    inside = (P @ s > yL.min() - 0.10) & (P @ s < yL.max() + 0.10) & (behind > 0.12) & (behind < A_BACK_GAP_M[1])
    out.back_points = int(inside.sum())
    side = (out.width_low_m is not None and out.width_low_m >= A_SIDE_WIDTH_M
            and out.width_top_m <= A_SIDE_TAPER * out.width_low_m)
    if out.back_points >= A_BACK_MIN_POINTS and np.ptp(hP[inside]) > 0.3 * top:
        b_b, a_b = np.polyfit(hP[inside], (P @ g)[inside], 1)
        out.back_slope, out.back_gap_m = float(b_b), float(a_b - a_f)
        if abs(b_f - b_b) > 1e-6:
            out.back_meet_m = float((a_b - a_f) / (b_f - b_b))
        if (b_b <= A_BACK_SLOPE and A_BACK_GAP_M[0] <= out.back_gap_m <= A_BACK_GAP_M[1]
                and out.back_meet_m is not None
                and 0.7 * top <= out.back_meet_m <= (top + A_MEET_ABOVE_CUT_M if top_cut else 1.3 * top + 0.2)):
            out.a_frame, out.why = True, (f"a second half behind the near one: {out.back_gap_m:.2f} m apart at the floor, "
                                          f"meeting at {out.back_meet_m:.2f} m (top {top:.2f} m)")
            return out
    if side:
        out.a_frame, out.why = True, f"a triangle seen from the side: {out.width_low_m:.2f} m wide at the feet, {out.width_top_m:.2f} m at the top"
    elif out.wall_gap_m is not None and abs(out.wall_gap_m) <= LEAN_WALL_GAP_M and out.back_points < A_BACK_MIN_POINTS:
        out.a_frame, out.why = False, f"one half, its top {out.wall_gap_m:.2f} m from the wall behind it"
    return out


def outline_fill(points: np.ndarray, sample_area: float) -> float:
    """Share of the points' outline in the image that the points cover: about 1 for a solid
    surface, about a half for a ladder (rails and rungs with gaps between them).

    points       (N, 3), optical frame, taken from a regular pixel grid
    sample_area  area of the image that one point stands for, in normalised image coordinates
                 ((pixel step / fx) * (pixel step / fy)); see `box_sample_area`

    The outline is the smallest rectangle around the points in the image, turned to their
    long axis. Fails to see a solid when: the solid is L-shaped or ragged (the rectangle is
    then much larger than the thing), or many of its depth pixels are missing. In both cases
    the answer is too low, which leaves things as they were without this test."""
    q = points[:, :2] / points[:, 2:3]
    c = q.mean(axis=0)
    _, v = np.linalg.eigh(np.cov((q - c).T))
    a, b = (q - c) @ v[:, 1], (q - c) @ v[:, 0]
    area = float((np.percentile(a, 99.5) - np.percentile(a, 0.5)) * (np.percentile(b, 99.5) - np.percentile(b, 0.5)))
    return float(min(1.0, len(q) * sample_area / max(area, 1e-12)))


def _horizontal_axes(up: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(sideways, ahead): two horizontal unit vectors, `ahead` along the camera's viewing direction."""
    side = np.cross(up, [0.0, 0.0, 1.0])
    side /= np.linalg.norm(side)
    return side, np.cross(side, up)


def _slice_fronts(slice_id: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(slice ids, front range of each slice): the 5th percentile of z, at least the third nearest point."""
    order = np.lexsort((z, slice_id))
    sid, zs = slice_id[order], z[order]
    starts = np.r_[0, np.nonzero(np.diff(sid))[0] + 1]
    counts = np.diff(np.r_[starts, len(sid)])
    return sid[starts], zs[starts + np.minimum(counts - 1, np.maximum(2, counts // 20))]


def in_box(points: np.ndarray, box: tuple[float, float, float, float], k: tuple[float, float, float, float]) -> np.ndarray:
    """Which points (optical frame) project into the pixel box (x0, y0, x1, y1)."""
    fx, fy, cx, cy = k
    u, v = points[:, 0] / points[:, 2] * fx + cx, points[:, 1] / points[:, 2] * fy + cy
    return (u >= box[0]) & (u <= box[2]) & (v >= box[1]) & (v <= box[3])


def segment_ladder(points: np.ndarray, heights: np.ndarray, up: np.ndarray,
                   rng: np.random.Generator | None = None, depth_sigma=d457_depth_sigma,
                   core: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """Which of the points belong to the ladder (boolean mask), and what was removed.

    points       (N, 3) everything seen inside the detector's box (widened a little so that the
                 wall is visible on both sides of the ladder), camera optical frame (z = range)
    heights      (N,) height of each point above the floor
    up           unit vector pointing up, same frame
    depth_sigma  range -> standard deviation of the depth at that range, metres
    core         (N,) bool: the point is inside the box as the detector drew it (see `in_box`).
                 With it, "the front" is the front of what is inside that box, and a piece
                 that lies mostly in the widened margin is not taken for the ladder. Without it
                 a big bag that reaches into the margin, nearer than the ladder, is measured
                 instead of the ladder (seen in simulation: 84 deg for a ladder at 68 deg).

    info["wall"] is a boolean mask of the points removed as wall."""
    rng = rng or np.random.default_rng(0)
    wall_mask = np.zeros(len(points), bool)
    info = {"floor": 0, "walls": 0, "background": 0, "clutter": 0, "wall": wall_mask}
    keep = heights > FLOOR_BAND_M
    info["floor"] = int((~keep).sum())
    if keep.sum() < 30:
        return np.zeros(len(points), bool), info
    z = points[:, 2]
    side, _ = _horizontal_axes(up)
    lateral = points @ side
    # Typical noise of the nearer half of what is in the box: that is where the ladder is.
    sigma = float(depth_sigma(np.percentile(z[keep], 25)))
    wall_thr = max(WALL_THRESHOLD_M, 2.5 * sigma)
    box_span = np.percentile(lateral[keep], 99) - np.percentile(lateral[keep], 1)

    # One wall behind the ladder. Three things make a plane a wall and not part of the ladder:
    # it is vertical, nothing is visible behind it (walls are opaque; behind a slab cut through
    # a steep ladder there is more ladder, or the wall), and it runs across the whole box
    # (the ladder only fills the middle of it).
    idx = np.nonzero(keep)[0]
    fit = fit_vertical_plane(points[idx], up, threshold=wall_thr, rng=rng)
    if fit is not None and fit[2].mean() >= WALL_MIN_SHARE:
        q = points[idx][fit[2]]
        c = q.mean(axis=0)
        flat = (q - c) - np.outer((q - c) @ up, up)
        direction = np.linalg.svd(flat, full_matrices=False)[2][0]
        n = np.cross(up, direction)
        n /= np.linalg.norm(n)
        if n @ c < 0:
            n = -n                                         # make the normal point away from the camera
        signed = (points[idx] - c) @ n
        wall = np.abs(signed) < wall_thr
        behind = float((signed > wall_thr).mean())
        span = np.percentile(lateral[idx][wall], 99) - np.percentile(lateral[idx][wall], 1)
        if behind < 0.03 and span >= 0.85 * box_span:
            keep[idx[wall]] = False
            wall_mask[idx[wall]] = True
            info["walls"] = int(wall.sum())

    # Front of each height slice: at every height the ladder is nearer than what stands behind it.
    idx = np.nonzero(keep)[0]
    if len(idx) < 30:
        return np.zeros(len(points), bool), info
    slice_id = np.floor(heights[idx] / SLICE_M).astype(np.int64)
    ids, front = _slice_fronts(slice_id, z[idx])
    inside = core[idx] if core is not None else None
    if inside is not None and inside.sum() >= 30:
        ids_core, front_core = _slice_fronts(slice_id[inside], z[idx][inside])
        front[np.searchsorted(ids, ids_core)] = front_core          # slices with nothing inside the box keep their own front
    front_per_point = front[np.searchsorted(ids, slice_id)]
    in_front = z[idx] <= front_per_point + FRONT_MARGIN_M + 2.0 * depth_sigma(front_per_point)
    keep[idx[~in_front]] = False
    info["background"] = int((~in_front).sum())

    idx = np.nonzero(keep)[0]
    if len(idx) < 30:
        return np.zeros(len(points), bool), info
    labels = connected_pieces(points[idx], voxel=max(VOXEL_M, 2.5 * sigma))
    sizes = np.bincount(labels)
    best, best_range = None, np.inf
    for piece in range(min(len(sizes), 12)):               # pieces come largest first
        if sizes[piece] < max(60, 0.1 * sizes[0]):
            break
        member = labels == piece
        h = heights[idx][member]
        if np.percentile(h, 99) - np.percentile(h, 1) < MIN_PIECE_HEIGHT_M:
            continue
        if core is not None and core[idx][member].mean() < CORE_MIN_SHARE:
            continue                                       # stands next to the detector's box, not in it
        rng_m = float(np.median(z[idx][member]))
        if rng_m < best_range:
            best, best_range = piece, rng_m
    mask = np.zeros(len(points), bool)
    if best is not None:
        mask[idx[labels == best]] = True
    info["clutter"] = int(len(idx) - mask.sum())
    return mask, info


def _what_it_stands_on(points: np.ndarray, heights: np.ndarray, up: np.ndarray, ladder: np.ndarray,
                       wall: np.ndarray) -> tuple[float | None, bool, list[str], bool]:
    """Height of the ladder's feet above the floor: (base height or None, on a raised surface?,
    notes, doubt). `doubt` is set when the view shows something that could be a pallet without
    proving it; other views of the same ladder must then not conclude "on the floor".

    A pallet top is a large flat patch at one height. The ladder stands on it if the rails just
    above that height are over the patch and do not continue below it outside the patch (a
    ladder standing on the floor in front of a pallet does). The pallet's own side faces, which
    are usually connected to the ladder's points, are inside the patch's outline and do not count.
    The ladder alone has no such patch: below half a metre its rails and rungs cover less than a
    tenth of a square metre of ground."""
    notes: list[str] = []
    hL = heights[ladder]
    side, ahead = _horizontal_axes(up)

    def cells_of(p: np.ndarray) -> np.ndarray:
        return np.floor(np.stack([p @ side, p @ ahead], axis=1) / SLAB_CELL_M).astype(np.int64)

    def share_near(p: np.ndarray, cells: set, reach: int) -> float:
        own = {tuple(c) for c in cells_of(p)}
        if not own:
            return 0.0
        steps = range(-reach, reach + 1)
        return sum(1 for (i, j) in own if any((i + di, j + dj) in cells for di in steps for dj in steps)) / len(own)

    centre = points[ladder][hL < np.percentile(hL, 20)].mean(axis=0)
    rel = points - centre
    horizontal = np.linalg.norm(rel - np.outer(rel @ up, up), axis=1)
    # The surface under the ladder, not the ladder itself: its rails would hide the level top.
    low = (heights > FLOOR_BAND_M) & (heights < 0.6) & (horizontal < 1.0) & ~wall & ~ladder
    if low.sum() > 50:
        uniq, inv = np.unique(cells_of(points[low]), axis=0, return_inverse=True)
        tops = np.zeros(len(uniq))
        np.maximum.at(tops, inv.ravel(), heights[low])
        hist, edges = np.histogram(tops, bins=np.arange(FLOOR_BAND_M, 0.62, 0.02))
        b = int(hist.argmax())
        level = (tops >= edges[b] - 0.02) & (tops < edges[b + 1] + 0.02)
        area = float(level.sum()) * SLAB_CELL_M ** 2
        if area >= SLAB_MIN_AREA_M2:
            slab_h = float(np.median(tops[level]))
            if slab_h < SLAB_MIN_HEIGHT_M:
                # A few centimetres above the floor band is where floor noise and the shadow at
                # the ladder's feet end up. Not a pallet, but not proof of bare floor either.
                notes.append(f"low level patch at {slab_h * 100:.0f} cm: floor noise or a thin board, cannot tell")
                return None, False, notes, True
            slab_cells = {tuple(c) for c in uniq[level]}
            above = points[ladder][(hL > slab_h + 0.03) & (hL < slab_h + 0.30)]
            below = points[ladder][(hL > FLOOR_BAND_M) & (hL < slab_h - 0.04)]
            over_slab = share_near(above, slab_cells, 1)
            outside_below = len(below) * (1.0 - share_near(below, slab_cells, 2)) if len(below) else 0.0
            if len(above) >= 20 and over_slab >= 0.4 and outside_below < 0.3 * len(above):
                notes.append(f"horizontal surface of {area:.2f} m2 at {slab_h * 100:.0f} cm under the ladder")
                return slab_h, True, notes, False

    k = min(len(hL) - 1, max(5, len(hL) // 400))
    lowest = float(np.partition(hL, k)[k])                # lowest ladder point, ignoring a few stray ones
    feet = points[ladder][hL < lowest + 0.08].mean(axis=0)
    rel = points - feet
    horizontal = np.linalg.norm(rel - np.outer(rel @ up, up), axis=1)
    floor_seen = int(((horizontal < 0.25) & (heights < FLOOR_BAND_M) & (heights > -0.05)).sum())
    if lowest <= FLOOR_BAND_M + 0.03 and floor_seen > 20:
        # Ladder feet are small: two or four spots, each a rail wide. Something that is wide and
        # continuous right at the floor is the side of a pallet or a box under the ladder.
        base = points[ladder][hL < FLOOR_BAND_M + 0.08]
        bins = len(np.unique(np.floor((base @ side) / SLAB_CELL_M).astype(np.int64)))
        if bins > FEET_MAX_BINS:
            notes.append(f"something {bins * SLAB_CELL_M:.1f} m wide at the base: a pallet edge or a box, cannot tell")
            return None, False, notes, True
        return 0.0, False, notes, False                   # the ladder's lowest points merge into the floor
    if floor_seen > 40:
        # The lowest point we kept is above a floor we can see. That is either a ladder on
        # something small, or (far more often, on real boxes) a box or a segmentation that
        # caught only the upper part. We cannot tell, so we do not report a height.
        notes.append(f"lowest ladder point kept is {lowest * 100:.0f} cm above the floor: cannot tell what it stands on")
        return None, False, notes, False
    notes.append("feet not in view")
    return None, False, notes, False


def measure_scene(points: np.ndarray, floor, min_points: int = 150, min_length_m: float = 0.6,
                  systematic_deg: float = SYSTEMATIC_DEG, rng: np.random.Generator | None = None,
                  max_range_m: float = MAX_MEASURE_RANGE_M, sample_area: float | None = None,
                  core: np.ndarray | None = None, top_cut: bool = False) -> SceneMeasurement:
    """Everything seen in a detector's box -> the ladder's angle, base height and extent.

    points  (N, 3) in the camera's optical frame (floor included: it is needed for the base height)
    floor   ssp.floor.Floor for the same frame

    Angle: long axis of the ladder points (PCA) against "up" when the visible part is clearly
    longer than wide; otherwise the tilt of the plane through them. Both are computed and their
    difference is added to the uncertainty, as is `systematic_deg` (how well we know "up"; it
    grows with range) and twice that if the floor was assumed instead of measured.

    A ladder further away than `max_range_m` is not measured at all: see MAX_MEASURE_RANGE_M.

    Of a two-sided ladder only the half facing the camera is kept (the other half is "behind"),
    so the angle is that half's and `planar` cannot tell the two kinds apart. Whether the angle
    matters is decided by the ladder's type, not here.

    Base height: 0.0 when the ladder reaches down to the floor, the height of the raised
    surface when it stands on one, otherwise None (see `_what_it_stands_on`).

    With `sample_area` (see `box_sample_area`) the kept points are also tested for gaps: a
    surface without gaps is not a ladder but something standing in front of it (the detector's
    box is around the ladder, the nearest tall thing inside the box is not), or not a ladder at
    all. It gets a position but no angle and no base height.

    `core` marks the points inside the box as the detector drew it; see `segment_ladder`."""
    up = np.asarray(floor.normal, float)
    heights = floor.height(points)
    mask, info = segment_ladder(points, heights, up, rng, core=core)
    n = int(mask.sum())
    beside = False
    if n < min_points and core is not None:
        # Nothing tall inside the box itself: a ladder 3 to 4 m away is a few depth pixels wide and
        # often not resolved. The nearest tall thing in the widened box still says where to go
        # and look (on the organisers' bag that is how the two ladders at the door are found).
        # It gives a position and nothing else.
        mask, info = segment_ladder(points, heights, up, rng)
        n = int(mask.sum())
        beside = n >= min_points
    if n < min_points:
        return SceneMeasurement(False, f"only {n} ladder points after removing floor ({info['floor']}), walls "
                                f"({info['walls']}), background ({info['background']}) and clutter ({info['clutter']})", n_points=n)
    range_m = float(np.median(points[mask][:, 2]))
    if range_m > max_range_m:
        hm = heights[mask]                      # where it stands is still worth knowing: it locates the ladder
        return SceneMeasurement(False, f"too far for a reliable measurement ({range_m:.1f} m, limit {max_range_m:.1f} m)",
                                range_m=range_m, n_points=n, top_height_m=float(hm.max()),
                                foot_xyz=points[mask][hm <= np.percentile(hm, 20)].mean(axis=0))
    if beside:
        hm = heights[mask]
        return SceneMeasurement(False, "nothing measurable inside the detector's box: position from the nearest thing beside it",
                                range_m=range_m, n_points=n, top_height_m=float(hm.max()),
                                foot_xyz=points[mask][hm <= np.percentile(hm, 20)].mean(axis=0))
    base_height, on_slab, notes, base_doubt = _what_it_stands_on(points, heights, up, mask, info["wall"])
    L, hL = points[mask], heights[mask]
    if on_slab:                                           # measure the ladder itself, not the pallet's edge
        L, hL = L[hL > base_height + 0.03], hL[hL > base_height + 0.03]
    if len(L) < min_points:
        return SceneMeasurement(False, "too few points above what the ladder stands on", base_height_m=base_height,
                                stands_on_slab=on_slab, n_points=len(L), notes=tuple(notes), base_doubt=base_doubt)

    c = L.mean(axis=0)
    w, v = np.linalg.eigh(np.cov((L - c).T))              # ascending eigenvalues
    axis, normal = v[:, 2], v[:, 0]
    along = (L - c) @ axis
    length = float(np.percentile(along, 99.5) - np.percentile(along, 0.5))
    across = (L - c) @ v[:, 1]
    width = float(np.percentile(across, 99.5) - np.percentile(across, 0.5))
    thickness = float(np.sqrt(max(w[0], 0.0)))
    # Depth noise makes a flat ladder look thicker; allow for it before calling it not flat.
    planar = thickness < float(np.hypot(PLANAR_THICKNESS_M, d457_depth_sigma(range_m)))
    theta_axis = float(np.degrees(np.arcsin(np.clip(abs(axis @ up), 0.0, 1.0))))
    theta_plane = float(np.degrees(np.arccos(np.clip(abs(normal @ up), 0.0, 1.0))))
    elongated = w[2] / max(w[1], 1e-12) >= 4.0
    foot = L[hL < np.percentile(hL, 3.0) + 0.10].mean(axis=0)
    facing = normal if normal @ c < 0 else -normal       # the camera is at the origin: point the normal at it
    fill = outline_fill(L, sample_area) if sample_area else None
    try:
        shape = ladder_shape(points, heights, up, mask, info["wall"], top_cut=top_cut)
    except (np.linalg.LinAlgError, ValueError):
        shape = None
    common = dict(shape=shape, base_height_m=base_height, stands_on_slab=on_slab, planar=bool(planar), thickness_m=thickness,
                  length_m=length, width_m=width, top_height_m=float(hL.max()), range_m=range_m, foot_xyz=foot, n_points=len(L),
                  normal_xyz=facing if planar else None, fill=fill, base_doubt=base_doubt)
    if length < min_length_m:
        return SceneMeasurement(False, f"visible length only {length:.2f} m", notes=tuple(notes), **common)
    if fill is not None and fill >= SOLID_FILL:
        notes.append(f"a surface without gaps ({fill * 100:.0f} % of its outline is filled, a ladder is mostly gaps): "
                     "no angle, no base height")
        common.update(base_height_m=None, stands_on_slab=False)
        return SceneMeasurement(True, angle_deg=None, sigma_deg=None, notes=tuple(notes), **common)
    if not planar:
        notes.append(f"points are not on one plane (thickness {thickness * 100:.0f} cm): no angle")
        return SceneMeasurement(True, angle_deg=None, sigma_deg=None, notes=tuple(notes), **common)
    if not elongated and width > ANGLE_MAX_WIDTH_M:
        # A wide, squarish patch: a big bag or a box in front of the ladder, or the ladder merged
        # with it. Its tilt says nothing about the ladder.
        notes.append(f"points form a patch {length:.1f} x {width:.1f} m, not a ladder shape: no angle")
        return SceneMeasurement(True, angle_deg=None, sigma_deg=None, notes=tuple(notes), **common)
    angle = theta_axis if elongated else theta_plane
    perp = np.sqrt(max(w[0] + w[1], 0.0)) if elongated else thickness
    random_deg = float(np.degrees(perp / max(length, 1e-6) * np.sqrt(12.0 / len(L))))
    systematic = systematic_deg + SYSTEMATIC_DEG_PER_M * max(0.0, range_m - SYSTEMATIC_FROM_M)
    sigma = float(np.sqrt(random_deg ** 2 + (systematic * (2.0 if floor.assumed else 1.0)) ** 2
                          + (theta_axis - theta_plane) ** 2))
    notes.append(f"axis {theta_axis:.1f} deg, plane {theta_plane:.1f} deg")
    return SceneMeasurement(True, angle_deg=angle, sigma_deg=sigma, notes=tuple(notes), **common)


def _box_window(shape: tuple[int, int], box: tuple[float, float, float, float], max_points: int,
                grow: float) -> tuple[int, int, int, int, int]:
    """(x0, x1, y0, y1, step): the pixels of the grown box inside the image, and every how many
    of them are taken so that at most `max_points` remain."""
    h, w = shape
    x0, y0, x1, y1 = box
    gx, gy = grow * (x1 - x0), grow * (y1 - y0)
    x0, x1 = int(max(0, math.floor(x0 - gx))), int(min(w, math.ceil(x1 + gx)))
    y0, y1 = int(max(0, math.floor(y0 - gy))), int(min(h, math.ceil(y1 + gy)))
    step = max(1, int(math.ceil(math.sqrt(max(0, x1 - x0) * max(0, y1 - y0) / max_points))))
    return x0, x1, y0, y1, step


def box_sample_area(shape: tuple[int, int], box: tuple[float, float, float, float], k: tuple[float, float, float, float],
                    max_points: int = 60000, grow: float = 0.0) -> float:
    """Area of the image one point of `points_in_box` stands for, in normalised image coordinates."""
    step = _box_window(shape, box, max_points, grow)[4]
    return (step / k[0]) * (step / k[1])


def points_in_box(depth_m: np.ndarray, box: tuple[float, float, float, float], k: tuple[float, float, float, float],
                  max_points: int = 60000, z_max: float = 8.0, grow: float = 0.0) -> np.ndarray:
    """Back-project the valid depth pixels inside a box (x0, y0, x1, y1) of an image whose depth
    is in the same pixel grid (registered depth for a box from the colour image). `grow` widens
    the box by that fraction on each side, so that the floor next to the feet is included."""
    fx, fy, cx, cy = k
    x0, x1, y0, y1, step = _box_window(depth_m.shape, box, max_points, grow)
    if x1 <= x0 or y1 <= y0:
        return np.zeros((0, 3))
    v, u = np.mgrid[y0:y1:step, x0:x1:step]
    z = depth_m[v, u].astype(np.float64)
    ok = (z > 0.2) & (z < z_max)
    return np.column_stack(((u[ok] - cx) * z[ok] / fx, (v[ok] - cy) * z[ok] / fy, z[ok]))
