"""Things on a construction site that are not ladders but look a little like one: rails, bars,
slats, steps. Ground truth for every one of them: is_ladder = false.

Each distractor is an `L.Box` (name, kind, centre, full size, yaw) in `Site.distractors`, built
here from primitives. Frame of a distractor: origin at the centre of its footprint on the floor,
+x towards its front (the side a person walks up to), +z up; `yaw_deg` is the direction its
front faces in the map, as for a ladder's `aisle_yaw_deg`. Geoms are named "<name>/<part>".

The older kinds shelf, scaffold and railing are built in sim/scene.py (_distractor_xml); the
kinds here are dispatched from there.

None of the sizes below is measured on the course; every one is our guess (CONFIRM) unless a
source is given.
"""
from __future__ import annotations

import math

from . import layout as L

# Building staircase, straight flight. Riser 15-17 cm is the task's range; 16 cm chosen. CONFIRM
STAIR_RISER_M = 0.16        # CONFIRM
STAIR_TREAD_M = 0.28        # going of one step. CONFIRM
STAIR_WIDTH_M = 1.0         # CONFIRM
STAIR_HANDRAIL_M = 0.90     # handrail height above the step nosings. CONFIRM

CHAIR_SEAT_M = 0.45         # seat height of a slatted chair. CONFIRM
CHAIR_BACK_M = 0.88         # top of the backrest. CONFIRM


def _f(values) -> str:
    return " ".join(f"{v:.6g}" for v in values)


class _Body:
    def __init__(self, d: L.Box):
        self.d = d
        self.rows = [f'<body name="{d.name}" pos="{_f((*d.center, d.z0))}" euler="0 0 {d.yaw_deg:.5g}">']

    def box(self, part: str, centre, half, material: str, euler: str = "") -> None:
        e = f' euler="{euler}"' if euler else ""
        self.rows.append(f'<geom name="{self.d.name}/{part}" type="box" size="{_f(half)}" pos="{_f(centre)}"{e} material="{material}"/>')

    def bar(self, part: str, p0, p1, r: float, material: str) -> None:
        """Round bar from p0 to p1 (a capsule)."""
        self.rows.append(f'<geom name="{self.d.name}/{part}" type="capsule" size="{r:.4g}" fromto="{_f((*p0, *p1))}" material="{material}"/>')

    def xml(self) -> str:
        return "\n".join(self.rows + ["</body>"])


def staircase_steps(size: tuple[float, float, float]) -> int:
    return max(2, round(size[2] / STAIR_RISER_M))


def _staircase(d: L.Box) -> str:
    """Solid straight flight that rises away from its front (+x): the bottom step faces the
    aisle. Handrails (posts and a sloping rail) on both sides."""
    sx, sy, sz = d.size
    b = _Body(d)
    n = staircase_steps(d.size)
    rise, going = sz / n, sx / n
    for k in range(n):                                   # step k: solid from the back (-sx/2) to its nosing, floor to its top
        nosing = sx / 2 - k * going
        b.box(f"step{k}", ((nosing - sx / 2) / 2, 0.0, (k + 1) * rise / 2),
              ((nosing + sx / 2) / 2, sy / 2, (k + 1) * rise / 2), "wall")
    for side, tag in ((1, "l"), (-1, "r")):
        y = side * (sy / 2 - 0.04)
        top_front = (sx / 2 - going / 2, y, rise + STAIR_HANDRAIL_M)
        top_back = (-sx / 2 + going / 2, y, sz + STAIR_HANDRAIL_M)
        b.bar(f"handrail_{tag}", top_front, top_back, 0.022, "steel")
        for j, x in enumerate((sx / 2 - going / 2, 0.0, -sx / 2 + going / 2)):
            floor = rise * (1 + int((sx / 2 - x) / going))
            z_rail = top_front[2] + (top_back[2] - top_front[2]) * (sx / 2 - going / 2 - x) / (sx - going)
            b.bar(f"post_{tag}{j}", (x, y, min(floor, sz)), (x, y, z_rail), 0.02, "steel")
    return b.xml()


def _slatted_chair(d: L.Box) -> str:
    """Four legs, a seat of slats, a backrest of horizontal slats at the rear (-x)."""
    sx, sy, _ = d.size
    b = _Body(d)
    hx, hy = sx / 2 - 0.02, sy / 2 - 0.02
    for i, x in enumerate((hx, -hx)):
        for j, y in enumerate((hy, -hy)):
            top = CHAIR_BACK_M if x < 0 else CHAIR_SEAT_M
            b.box(f"leg{i}{j}", (x, y, top / 2), (0.018, 0.018, top / 2), "wood")
    for k in range(5):                                   # seat slats, front to back
        x = hx - k * (2 * hx) / 4
        b.box(f"seat{k}", (x, 0.0, CHAIR_SEAT_M), (0.03, hy + 0.01, 0.01), "wood")
    for k in range(4):                                   # backrest slats: what looks like rungs
        z = CHAIR_SEAT_M + 0.1 + k * (CHAIR_BACK_M - CHAIR_SEAT_M - 0.12) / 3
        b.box(f"back{k}", (-hx, 0.0, z), (0.012, hy + 0.01, 0.025), "wood")
    return b.xml()


BUILDERS = {"staircase": _staircase, "slatted_chair": _slatted_chair}


def distractor_xml(d: L.Box) -> str:
    return BUILDERS[d.kind](d)


def staircase(name: str, front_xy: tuple[float, float], yaw_deg: float, steps: int = 10,
              width_m: float = STAIR_WIDTH_M) -> L.Box:
    """A flight whose bottom nosing is at `front_xy` and that rises away from `yaw_deg`."""
    run = steps * STAIR_TREAD_M
    a = math.radians(yaw_deg)
    centre = (front_xy[0] - run / 2 * math.cos(a), front_xy[1] - run / 2 * math.sin(a))
    return L.Box(name, "staircase", centre, (run, width_m, steps * STAIR_RISER_M), yaw_deg)


def slatted_chair(name: str, xy: tuple[float, float], yaw_deg: float) -> L.Box:
    return L.Box(name, "slatted_chair", xy, (0.45, 0.45, CHAIR_BACK_M), yaw_deg)
