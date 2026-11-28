"""Ladder geometry: a `Ladder` from the layout -> boxes in the ladder's own frame.

Ladder frame: origin on the surface the feet stand on (leaning: midpoint between the feet,
step: centre of the footprint), +x towards the aisle (the labelled side), +z up. The ladder
leans back, towards -x.

A rail at angle theta to the horizontal has direction u = (-cos theta, 0, sin theta) and its
aisle-side face has normal n = (sin theta, 0, cos theta). A sticker at height h above the
feet therefore sits at distance h / sin(theta) along the rail.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import layout as L

ALU = "alu"
RED = "red"
STRAP = "strap"


@dataclass
class Part:
    name: str
    half_size: tuple[float, float, float]
    pos: np.ndarray            # centre, ladder frame
    rot: np.ndarray            # 3x3, columns = the box axes in the ladder frame
    material: str
    collide: bool = True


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


def front_rail(ladder: L.Ladder) -> tuple[np.ndarray, float, float]:
    """(foot of the labelled rail, rail angle in degrees, rail length), ladder frame."""
    y = ladder.width_m / 2 - L.RAIL_W / 2
    if ladder.ladder_type == L.LEANING:
        return np.array([0.0, y, 0.0]), ladder.angle_deg, ladder.length_m
    x_front = L.step_half_depth(ladder.length_m)
    return np.array([x_front, y, 0.0]), L.STEP_FRONT_DEG, ladder.length_m / math.sin(math.radians(L.STEP_FRONT_DEG))


def sticker_pose(ladder: L.Ladder, height_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Centre and rotation of a sticker on the labelled rail, `height_m` above the feet.

    Rotation columns: sticker x = ladder y (to the right when seen from the aisle),
    sticker y = up along the rail, sticker z = out of the rail towards the aisle.
    """
    foot, angle, _ = front_rail(ladder)
    u, n = _rail_dirs(angle)
    off = L.RAIL_D / 2 + 0.0015                      # rail centre line -> sticker centre, along n
    # The face is tilted, so stepping out along n also raises the point by off * n_z: take that off.
    pos = foot + u * ((height_m - off * n[2]) / math.sin(math.radians(angle))) + n * off
    return pos, np.column_stack([np.array([0.0, 1.0, 0.0]), u, n])


def label_height(ladder: L.Ladder) -> float:
    """Height of the inspection label's centre: it sits directly above the tag on the rail."""
    _, angle, _ = front_rail(ladder)
    along = L.TAG_SIZE / 2 + 0.01 + L.LABEL_SIZE[1] / 2
    return L.TAG_HEIGHT + along * math.sin(math.radians(angle))


def _foot_cap(name: str, foot: np.ndarray, u: np.ndarray) -> Part:
    return _beam(name, foot - u * 0.005, foot + u * 0.06, L.RAIL_D / 2 + 0.004, L.RAIL_W / 2 + 0.004, RED)


def _leaning_parts(ladder: L.Ladder) -> list[Part]:
    u, _ = _rail_dirs(ladder.angle_deg)
    y = ladder.width_m / 2 - L.RAIL_W / 2
    parts = []
    for side, tag in ((+1, "l"), (-1, "r")):
        foot = np.array([0.0, side * y, 0.0])
        parts.append(_beam(f"rail_{tag}", foot, foot + u * ladder.length_m, L.RAIL_D / 2, L.RAIL_W / 2))
        parts.append(_foot_cap(f"foot_{tag}", foot, u))
    s, k = 0.28, 0
    while s < ladder.length_m - 0.15:
        c = u * s
        parts.append(_beam(f"rung_{k}", c + [0, -y, 0], c + [0, y, 0], 0.015, 0.015))
        s, k = s + 0.28, k + 1
    return parts


def _step_parts(ladder: L.Ladder) -> list[Part]:
    h = ladder.length_m                                  # hinge height
    half = L.step_half_depth(h)
    uf, _ = _rail_dirs(L.STEP_FRONT_DEG)
    y = ladder.width_m / 2 - L.RAIL_W / 2
    yr = y - 0.03                                        # rear frame is a little narrower
    top_x = half - h / math.tan(math.radians(L.STEP_FRONT_DEG))
    front_len = h / math.sin(math.radians(L.STEP_FRONT_DEG))
    parts = []
    for side, tag in ((+1, "l"), (-1, "r")):
        f_foot = np.array([half, side * y, 0.0])
        r_foot = np.array([-half, side * yr, 0.0])
        r_top = np.array([top_x - 0.02, side * yr, h - 0.04])
        parts.append(_beam(f"front_rail_{tag}", f_foot, f_foot + uf * front_len, L.RAIL_D / 2, L.RAIL_W / 2))
        parts.append(_beam(f"rear_rail_{tag}", r_foot, r_top, 0.012, 0.02))
        parts.append(_foot_cap(f"front_foot_{tag}", f_foot, uf))
        r_dir = (r_top - r_foot) / np.linalg.norm(r_top - r_foot)
        parts.append(_beam(f"rear_foot_{tag}", r_foot - r_dir * 0.005, r_foot + r_dir * 0.06, 0.016, 0.024, RED))

        # Spreader strap between the two halves at 0.85 m.
        z = 0.85
        a = f_foot + uf * (z / math.sin(math.radians(L.STEP_FRONT_DEG))) + [0, -side * 0.04, 0]
        b = r_foot + r_dir * (z / r_dir[2])
        if not ladder.spreader_loose:
            parts.append(_beam(f"strap_{tag}", a, b, 0.0125, 0.002, STRAP, collide=False))
        elif side > 0:                                   # slack: hangs in a V
            mid = (a + b) / 2 - [0, 0, 0.28]
            parts.append(_beam(f"strap_{tag}_a", a, mid, 0.0125, 0.002, STRAP, collide=False))
            parts.append(_beam(f"strap_{tag}_b", mid, b, 0.0125, 0.002, STRAP, collide=False))
        else:                                            # unhooked at the rear: hangs straight down
            parts.append(_beam(f"strap_{tag}", a, a - [0.02, 0, 0.55], 0.0125, 0.002, STRAP, collide=False))

    z, k = 0.25, 0
    while z < h - 0.2:                                   # treads, horizontal
        c = np.array([half, 0.0, 0.0]) + uf * (z / math.sin(math.radians(L.STEP_FRONT_DEG)))
        parts.append(_beam(f"step_{k}", c + [0, -y, 0], c + [0, y, 0], 0.04, 0.012))
        z, k = z + 0.25, k + 1
    parts.append(_beam("platform", [top_x - 0.02, -y, h - 0.02], [top_x - 0.02, y, h - 0.02], 0.12, 0.015))
    for k, z in enumerate((0.35, 0.9, 1.45)):            # rear cross braces
        if z < h - 0.2:
            x = -half + (top_x - 0.02 + half) * z / (h - 0.04)
            parts.append(_beam(f"brace_{k}", [x, -yr, z], [x, yr, z], 0.01, 0.015))
    return parts


def ladder_parts(ladder: L.Ladder) -> list[Part]:
    return _leaning_parts(ladder) if ladder.ladder_type == L.LEANING else _step_parts(ladder)
