"""Ladder geometry: a `Ladder` from the layout -> boxes in the ladder's own frame.

Ladder frame: origin on the surface the feet stand on (leaning: midpoint between the feet,
step: centre of the footprint), +x towards the aisle (the labelled side), +z up. The ladder
leans back, towards -x.

A rail at angle theta to the horizontal has direction u = (-cos theta, 0, sin theta) and its
aisle-side face has normal n = (sin theta, 0, cos theta). A sticker at height h above the
feet therefore sits at distance h / sin(theta) along the rail.

Two builders make all the types: the leaning family (Anlegeleiter, Schiebeleiter, Steckleiter)
and the standing family (Stehleiter one- or two-sided, Mehrzweckleiter, Podestleiter, Tritt).
The shapes are generic; they do not copy any manufacturer's product.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import layout as L

ALU = "alu"
RED = "red"
STRAP = "strap"
RUST = "rust"
# Scene material of the rails for each ladder material; rungs of a GFK ladder are aluminium.
RAIL_MATERIAL = {"aluminium": "alu", "steel": "steel", "wood": "wood_rail", "plastic": "gfk"}
RUNG_MATERIAL = {"aluminium": "alu", "steel": "steel", "wood": "wood_rail", "plastic": "alu"}
PICTOGRAM_SIZE = (0.06, 0.20)
BENT_DEG = 9.0            # kink of a bent rail
MISSING_RUNG_INDEX = 3
HALF_OPEN_FRACTION = 0.45  # a half-open stepladder: its rear feet stand this share of the full opening out. CONFIRM


@dataclass
class Part:
    name: str
    half_size: tuple[float, float, float]
    pos: np.ndarray            # centre, ladder frame
    rot: np.ndarray            # 3x3, columns = the box axes in the ladder frame
    material: str
    collide: bool = True
    shape: str = "box"         # "box" (half_size = half extents) or "capsule" (half_size = (radius, radius, half length))


def _beam(name: str, p0, p1, half_x: float, half_y: float, material: str = ALU, collide: bool = True) -> Part:
    """Box from p0 to p1. Its z axis runs along the beam; for a beam in the x-z plane its
    x axis is the aisle-side normal and its y axis is the ladder's y."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    z = p1 - p0
    length = float(np.linalg.norm(z))
    z /= length
    ref = np.array([0.0, 1.0, 0.0]) if abs(z[1]) < 0.9 else np.array([0.0, 0.0, 1.0])
    x = np.cross(ref, z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return Part(name, (half_x, half_y, length / 2), (p0 + p1) / 2, np.column_stack([x, y, z]), material, collide)


def _rail_dirs(angle_deg: float) -> tuple[np.ndarray, np.ndarray]:
    a = math.radians(angle_deg)
    return np.array([-math.cos(a), 0.0, math.sin(a)]), np.array([math.sin(a), 0.0, math.cos(a)])


def _build_angle(ladder: L.Ladder) -> float:
    """Angle the rails are built at: a ladder lying on the floor is a leaning ladder at 0 deg."""
    return ladder.lying_angle_deg if ladder.lying else ladder.rail_angle_deg


def front_rail(ladder: L.Ladder, side: int = 1) -> tuple[np.ndarray, float, float]:
    """(foot of the rail on that side, rail angle in degrees, rail length), ladder frame."""
    depth, face = ladder.rail_size
    y = side * (ladder.width_m / 2 - face / 2)
    if ladder.ladder_type == L.LEANING:
        flat = ladder.lying and not ladder.lying_side and ladder.lying_angle_deg == 0.0
        z0 = depth / 2 + 0.002 if flat else 0.0
        return np.array([0.0, y, z0]), _build_angle(ladder), ladder.length_m
    x_front = L.step_half_depth(ladder.length_m)
    return np.array([x_front, y, 0.0]), L.STEP_FRONT_DEG, ladder.length_m / math.sin(math.radians(L.STEP_FRONT_DEG))


def sticker_pose(ladder: L.Ladder, height_m: float, side: int = 1, back: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Centre and rotation of a sticker on a rail, `height_m` above the feet (for a ladder that
    lies on the floor: that far along the rail).

    Rotation columns: sticker x (to the right for someone reading it), sticker y (up along the
    rail), sticker z (out of the rail towards the reader). `back` puts it on the wall side."""
    foot, angle, _ = front_rail(ladder, side)
    u, n = _rail_dirs(angle)
    off = ladder.rail_size[0] / 2 + 0.0015           # rail centre line -> sticker centre, along n
    if ladder.lying:
        along = height_m
    else:
        # The face is tilted, so stepping out along n also raises the point by off * n_z: take that off.
        along = (height_m - (-off if back else off) * n[2]) / math.sin(math.radians(angle))
    if back:
        return foot + u * along - n * off, np.column_stack([np.array([0.0, -1.0, 0.0]), u, -n])
    return foot + u * along + n * off, np.column_stack([np.array([0.0, 1.0, 0.0]), u, n])


def label_height(ladder: L.Ladder) -> float:
    """Height of the inspection label's centre. Default: directly above the tag on the rail."""
    if ladder.label_height is not None:
        return ladder.label_height
    _, angle, _ = front_rail(ladder)
    along = L.TAG_SIZE / 2 + 0.01 + L.LABEL_SIZE[1] / 2
    return L.TAG_HEIGHT + along * (math.sin(math.radians(angle)) if not ladder.lying else 1.0)


def stickers(ladder: L.Ladder) -> list[tuple[str, tuple[float, float], np.ndarray, np.ndarray]]:
    """(name, (width, height), position, rotation) of every sticker on the ladder: the ArUco tag
    (ground-truth aid only), the inspection label unless it is missing, the pictogram strip
    unless that is the anomaly."""
    out = [("tag", (L.TAG_SIZE, L.TAG_SIZE), *sticker_pose(ladder, L.TAG_HEIGHT))]
    if not ladder.sticker.missing:
        out.append(("label", L.LABEL_SIZE, *sticker_pose(ladder, label_height(ladder), ladder.label_side,
                                                         back=ladder.sticker.facing_wall)))
    if "no_pictograms" not in ladder.anomalies and ladder.kind:      # hand-made site: none, as before
        _, angle, rail_len = front_rail(ladder)
        top = rail_len * (math.sin(math.radians(angle)) if not ladder.lying else 1.0)
        h = min(1.15, 0.72 * top)
        out.append(("pictogram", PICTOGRAM_SIZE, *sticker_pose(ladder, h, -ladder.label_side)))
    return out


def _foot_cap(name: str, foot: np.ndarray, u: np.ndarray, rail: tuple[float, float] = (L.RAIL_D, L.RAIL_W)) -> Part:
    return _beam(name, foot - u * 0.005, foot + u * 0.06, rail[0] / 2 + 0.004, rail[1] / 2 + 0.004, RED)


def _rail(name: str, foot: np.ndarray, u: np.ndarray, n: np.ndarray, length: float, material: str,
          bent: bool, half_x: float = L.RAIL_D / 2, half_y: float = L.RAIL_W / 2) -> list[Part]:
    """One rail; a bent one has a kink towards the aisle at 40 % of its length."""
    if not bent:
        return [_beam(name, foot, foot + u * length, half_x, half_y, material)]
    k = math.radians(BENT_DEG)
    u2 = u * math.cos(k) + n * math.sin(k)
    mid = foot + u * 0.4 * length
    return [_beam(name, foot, mid, half_x, half_y, material),
            _beam(name + "_bent", mid, mid + u2 * 0.6 * length, half_x, half_y, material)]


def _leaning_parts(ladder: L.Ladder) -> list[Part]:
    kind = ladder.checklist_type
    u, n = _rail_dirs(_build_angle(ladder))
    depth, face = ladder.rail_size
    y = ladder.width_m / 2 - face / 2
    rail_mat, rung_mat = RAIL_MATERIAL[ladder.material], RUNG_MATERIAL[ladder.material]
    length = ladder.length_m
    lower = 0.58 * length if kind == "extension" else length       # the upper section starts before the lower ends
    parts = []
    for side, tag in ((+1, "l"), (-1, "r")):
        foot, _, _ = front_rail(ladder, side)
        parts += _rail(f"rail_{tag}", foot, u, n, lower, rail_mat, bent=side > 0 and "bent_rail" in ladder.anomalies,
                       half_x=depth / 2, half_y=face / 2)
        if not ("missing_foot_cap" in ladder.anomalies and side < 0):
            parts.append(_foot_cap(f"foot_{tag}", foot, u, ladder.rail_size))
        if kind == "extension":                          # second section, in front of the first, a little narrower
            start = foot + u * 0.42 * length + n * 0.035 + np.array([0, -side * 0.04, 0])
            parts.append(_beam(f"rail2_{tag}", start, start + u * 0.58 * length, L.RAIL_D / 2, L.RAIL_W / 2, rail_mat))
            hook = RUST if "rust" in ladder.anomalies else "steel"
            parts.append(_beam(f"hook_{tag}", foot + u * 0.42 * length + n * 0.02, foot + u * (0.42 * length + 0.12) + n * 0.02,
                               0.03, 0.02, hook, collide=False))
        if kind == "sectional":                          # plugged sections: a sleeve at the joint
            joint = foot + u * 0.5 * length
            sleeve = RUST if "rust" in ladder.anomalies else rail_mat
            parts.append(_beam(f"sleeve_{tag}", joint - u * 0.07, joint + u * 0.07, L.RAIL_D / 2 + 0.006, L.RAIL_W / 2 + 0.006, sleeve))
    if ladder.setup_fault == "closed_stepladder_leaning":   # the folded rear frame lies right behind the front one
        for side, tag in ((+1, "l"), (-1, "r")):
            foot = front_rail(ladder, side)[0] - n * (depth + 0.006) + np.array([0, -side * 0.03, 0])
            parts.append(_beam(f"rear_rail_{tag}", foot, foot + u * (length - 0.05), 0.012, 0.02, rail_mat))
    base = front_rail(ladder, 1)[0] * [1, 0, 1]          # centre line: x and z of the feet, y = 0
    steps = ladder.tread == "step"                       # flat treads 80 mm deep at 250 mm (DGUV 208-016: >= 80 mm is a step)
    pitch = 0.25 if steps else 0.28
    s, k = pitch, 0
    while s < length - 0.15:
        if not ("missing_rung" in ladder.anomalies and k == MISSING_RUNG_INDEX):
            c = base + u * s + (n * 0.035 if kind == "extension" and s > 0.6 * length else 0)
            yy = y - (0.04 if kind == "extension" and s > 0.6 * length else 0)
            if steps:                                    # horizontal tread, its front edge at the rail's aisle face
                c = c + np.array([L.STEP_MIN_DEPTH_M / 2 - depth / 2, 0.0, 0.0])
                parts.append(_beam(f"rung_{k}", c + [0, -yy, 0], c + [0, yy, 0], L.STEP_MIN_DEPTH_M / 2, 0.012, rung_mat))
            else:
                parts.append(_beam(f"rung_{k}", c + [0, -yy, 0], c + [0, yy, 0], 0.015, 0.015, rung_mat))
        s, k = s + pitch, k + 1
    return parts


def _chain(name: str, a: np.ndarray, b: np.ndarray, sag: float, links: int = 6, radius: float = 0.008) -> list[Part]:
    """A slack strap from a to b as a static chain of capsules hanging in a parabola `sag` deep."""
    pts = [a + (b - a) * t - np.array([0.0, 0.0, 4 * sag * t * (1 - t)]) for t in np.linspace(0.0, 1.0, links + 1)]
    out = []
    for k, (p0, p1) in enumerate(zip(pts[:-1], pts[1:])):
        part = _beam(f"{name}_{k}", p0, p1, radius, radius, STRAP, collide=False)
        out.append(Part(part.name, (radius, radius, part.half_size[2]), part.pos, part.rot, STRAP, False, "capsule"))
    return out


def _step_parts(ladder: L.Ladder) -> list[Part]:
    kind = ladder.checklist_type
    h = ladder.length_m                                  # hinge height
    half = L.step_half_depth(h)
    uf, nf = _rail_dirs(L.STEP_FRONT_DEG)
    depth, face = ladder.rail_size
    y = ladder.width_m / 2 - face / 2
    yr = y - 0.03                                        # rear frame is a little narrower
    top_x = half - h / math.tan(math.radians(L.STEP_FRONT_DEG))
    front_len = h / math.sin(math.radians(L.STEP_FRONT_DEG))
    rail_mat, rung_mat = RAIL_MATERIAL[ladder.material], RUNG_MATERIAL[ladder.material]
    rung_like = kind == "multipurpose"                   # rungs instead of flat treads, on both halves
    both_sides = ladder.two_sided or rung_like
    has_spreader = kind in ("step", "multipurpose", "platform") and "spreader_missing" not in ladder.anomalies
    loose = ladder.spreader_loose or "spreader_loose" in ladder.anomalies
    fitting = RUST if "rust" in ladder.anomalies else "steel"
    parts = []
    # Half open: the rear feet stand only part of the way out (HALF_OPEN_FRACTION of the full opening). CONFIRM
    rear_x = top_x - 0.02 - HALF_OPEN_FRACTION * (top_x - 0.02 + half) if ladder.half_open else -half
    for side, tag in ((+1, "l"), (-1, "r")):
        f_foot = np.array([half, side * y, 0.0])
        r_foot = np.array([rear_x, side * yr, 0.0])
        r_top = np.array([top_x - 0.02, side * yr, h - 0.04])
        parts += _rail(f"front_rail_{tag}", f_foot, uf, nf, front_len, rail_mat,
                       bent=side > 0 and "bent_rail" in ladder.anomalies, half_x=depth / 2, half_y=face / 2)
        rear_half = (depth / 2, face / 2) if both_sides else (0.012, 0.02)
        parts.append(_beam(f"rear_rail_{tag}", r_foot, r_top, *rear_half, rail_mat))
        if not ("missing_foot_cap" in ladder.anomalies and side < 0):
            parts.append(_foot_cap(f"front_foot_{tag}", f_foot, uf, ladder.rail_size))
        r_dir = (r_top - r_foot) / np.linalg.norm(r_top - r_foot)
        parts.append(_beam(f"rear_foot_{tag}", r_foot - r_dir * 0.005, r_foot + r_dir * 0.06, 0.016, 0.024, RED))
        parts.append(_beam(f"hinge_{tag}", [top_x - 0.03, side * (y + 0.005), h - 0.07], [top_x + 0.03, side * (y + 0.005), h - 0.01],
                           0.012, 0.02, fitting, collide=False))
        if has_spreader and h > 1.1:                     # strap between the two halves
            z = min(0.85, 0.5 * h)
            a = f_foot + uf * (z / math.sin(math.radians(L.STEP_FRONT_DEG))) + [0, -side * 0.04, 0]
            b = r_foot + r_dir * (z / r_dir[2])
            if ladder.half_open:                         # not tensioned: hangs between the halves
                parts += _chain(f"strap_{tag}", a, b, sag=0.12)
            elif not loose:
                parts.append(_beam(f"strap_{tag}", a, b, 0.0125, 0.002, STRAP, collide=False))
            elif side > 0:                               # slack: hangs in a V
                mid = (a + b) / 2 - [0, 0, 0.28]
                parts.append(_beam(f"strap_{tag}_a", a, mid, 0.0125, 0.002, STRAP, collide=False))
                parts.append(_beam(f"strap_{tag}_b", mid, b, 0.0125, 0.002, STRAP, collide=False))
            else:                                        # unhooked at the rear: hangs straight down
                parts.append(_beam(f"strap_{tag}", a, a - [0.02, 0, 0.55], 0.0125, 0.002, STRAP, collide=False))

    spacing = 0.28 if rung_like else 0.25
    if ladder.n_steps:                                   # maker's step count: evenly up to the hinge, the top tread last
        heights = [h * (k + 1) / ladder.n_steps for k in range(ladder.n_steps)]
    else:
        heights, z = [], spacing
        while z < h - 0.2:
            heights.append(z)
            z += spacing
    for k, z in enumerate(heights):
        if not ("missing_rung" in ladder.anomalies and k == min(MISSING_RUNG_INDEX, 1 if h < 1.0 else MISSING_RUNG_INDEX)):
            c = np.array([half, 0.0, 0.0]) + uf * (z / math.sin(math.radians(L.STEP_FRONT_DEG)))
            tread = (0.015, 0.015) if rung_like else (0.04, 0.012)
            parts.append(_beam(f"step_{k}", c + [0, -y, 0], c + [0, y, 0], *tread, rung_mat))
        if both_sides:
            x = rear_x + (top_x - 0.02 - rear_x) * z / (h - 0.04)
            tread = (0.015, 0.015) if rung_like else (0.035, 0.012)
            parts.append(_beam(f"rear_step_{k}", [x, -yr, z], [x, yr, z], *tread, rung_mat))
    if not rung_like and not ladder.n_steps:
        depth = 0.25 if kind == "platform" else 0.12
        parts.append(_beam("platform", [top_x - 0.02, -y, h - 0.02], [top_x - 0.02, y, h - 0.02], depth, 0.015, rung_mat))
    if kind == "platform":                               # guard rail above the platform
        for side, tag in ((+1, "l"), (-1, "r")):
            parts.append(_beam(f"guard_post_{tag}", [top_x - 0.02, side * y, h], [top_x - 0.02, side * y, h + 0.95], 0.012, 0.012, rail_mat))
        parts.append(_beam("guard_bar", [top_x - 0.02, -y, h + 0.95], [top_x - 0.02, y, h + 0.95], 0.012, 0.012, rail_mat))
    if not both_sides:
        for k, z in enumerate((0.35, 0.9, 1.45)):        # rear cross braces
            if z < h - 0.2:
                x = rear_x + (top_x - 0.02 - rear_x) * z / (h - 0.04)
                parts.append(_beam(f"brace_{k}", [x, -yr, z], [x, yr, z], 0.01, 0.015, rail_mat))
    return parts


def ladder_parts(ladder: L.Ladder) -> list[Part]:
    return _leaning_parts(ladder) if ladder.ladder_type == L.LEANING else _step_parts(ladder)
