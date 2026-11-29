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


# Construction-site fence panel (Bauzaun): tube frame with a welded mesh, on two concrete feet. CONFIRM
FENCE_SIZE = (0.6, 3.5, 2.0)          # feet depth, panel length, height. CONFIRM
FENCE_MESH_M = 0.2                    # mesh pitch drawn (real mesh is finer; finer is slower to render). CONFIRM
TRESTLE_SIZE = (0.65, 1.0, 0.8)       # trestle (Bock): footprint depth, beam length, height. CONFIRM
RADIATOR_SIZE = (0.1, 1.0, 0.75)      # panel radiator on the wall, top at 0.75 m. CONFIRM
RADIATOR_FIN_M = 0.05                 # pitch of its vertical fins. CONFIRM
PALLET_EDGE_SIZE = (L.PALLET_H, L.PALLET_SIZE[0], L.PALLET_SIZE[1])   # EUR pallet (EN 13698-1) stood on its long edge


def _mesh_fence(d: L.Box) -> str:
    """Panel in the y-z plane: frame tubes, vertical and horizontal wires, two concrete feet."""
    _, sy, sz = d.size
    b = _Body(d)
    z0 = 0.12                                            # panel bottom above the floor
    for side, tag in ((1, "l"), (-1, "r")):
        y = side * (sy / 2 - 0.02)
        b.bar(f"post_{tag}", (0, y, z0), (0, y, sz), 0.02, "steel")
        b.box(f"foot_{tag}", (0, y, 0.075), (0.3, 0.12, 0.075), "wall")
    b.bar("top", (0, -sy / 2, sz), (0, sy / 2, sz), 0.02, "steel")
    b.bar("bottom", (0, -sy / 2, z0), (0, sy / 2, z0), 0.02, "steel")
    n_v = int(sy / FENCE_MESH_M)
    for k in range(1, n_v):
        y = -sy / 2 + k * sy / n_v
        b.bar(f"wire_v{k}", (0, y, z0), (0, y, sz), 0.003, "steel")
    n_h = int((sz - z0) / FENCE_MESH_M)
    for k in range(1, n_h):
        z = z0 + k * (sz - z0) / n_h
        b.bar(f"wire_h{k}", (0, -sy / 2, z), (0, sy / 2, z), 0.003, "steel")
    return b.xml()


def _trestle(d: L.Box) -> str:
    """Sawhorse: a beam along y on two splayed leg pairs, a brace between the legs of each pair."""
    sx, sy, sz = d.size
    b = _Body(d)
    b.box("beam", (0, 0, sz - 0.04), (0.05, sy / 2, 0.04), "wood")
    for side, tag in ((1, "l"), (-1, "r")):
        y = side * (sy / 2 - 0.1)
        for front, ftag in ((1, "f"), (-1, "b")):
            b.box(f"leg_{tag}{ftag}", (front * sx / 4, y, (sz - 0.08) / 2), (0.02, 0.035, (sz - 0.08) / 2 / math.cos(math.atan2(sx / 2, sz))),
                  "wood", euler=f"0 {-front * math.degrees(math.atan2(sx / 2, sz)):.4g} 0")
        b.box(f"brace_{tag}", (0, y, 0.3), (sx * 0.17, 0.015, 0.03), "wood")
    return b.xml()


def _pallet_on_edge(d: L.Box) -> str:
    """EUR pallet standing on its long edge: its deck boards are horizontal slats one above the other."""
    sx, sy, sz = d.size
    b = _Body(d)
    for k, z in enumerate((0.05, 0.22, 0.40, 0.58, 0.75)):       # five top deck boards
        b.box(f"deck{k}", (sx / 2 - 0.011, 0, z), (0.011, sy / 2, 0.05), "wood")
    for k, z in enumerate((0.05, 0.40, 0.75)):                    # three bottom boards
        b.box(f"bottom{k}", (-sx / 2 + 0.011, 0, z), (0.011, sy / 2, 0.05), "wood")
    for j, y in enumerate((-sy / 2 + 0.05, 0.0, sy / 2 - 0.05)):   # blocks and stringers: vertical columns
        b.box(f"block{j}", (0, y, sz / 2), (sx / 2 - 0.022, 0.05, sz / 2), "wood")
    return b.xml()


def _radiator(d: L.Box) -> str:
    """Panel radiator against the wall (its back at -x), vertical fins in front, on two brackets."""
    sx, sy, sz = d.size
    b = _Body(d)
    bottom = 0.15
    b.box("panel", (-sx / 2 + 0.02, 0, (bottom + sz) / 2), (0.02, sy / 2, (sz - bottom) / 2), "plasterboard")
    for k in range(int(sy / RADIATOR_FIN_M) + 1):
        y = -sy / 2 + k * RADIATOR_FIN_M
        b.box(f"fin{k}", (0.0, y, (bottom + sz) / 2), (0.03, 0.004, (sz - bottom) / 2), "plasterboard")
    for side, tag in ((1, "l"), (-1, "r")):
        b.box(f"bracket_{tag}", (-sx / 4, side * (sy / 2 - 0.1), bottom - 0.03), (sx / 4, 0.01, 0.03), "steel")
    return b.xml()


def _pallet_base(b: _Body, sx: float, sy: float) -> float:
    """A EUR pallet under a load: deck, three runners. Returns its height."""
    b.box("pallet_deck", (0, 0, L.PALLET_H - 0.011), (sx / 2, sy / 2, 0.011), "wood")
    for j, y in enumerate((-sy / 2 + 0.05, 0.0, sy / 2 - 0.05)):
        b.box(f"pallet_runner{j}", (0, y, 0.06), (sx / 2, 0.05, 0.06), "wood")
    return L.PALLET_H


def _brick_stack(d: L.Box) -> str:
    """Bricks on a pallet, in courses with gaps between them (DIN NF 240 x 115 x 71 mm)."""
    sx, sy, sz = d.size
    b = _Body(d)
    z = _pallet_base(b, sx, sy)
    nx, ny = int(sx // 0.245), int(sy // 0.12)
    courses = int((sz - z) // 0.075)
    for k in range(courses):
        for i in range(nx):
            for j in range(0, ny, 2):                     # every other row as one block: fewer geoms, same look
                x = -sx / 2 + 0.1225 + i * 0.245
                y = -sy / 2 + 0.06 + j * 0.12
                b.box(f"brick{k}_{i}_{j}", (x, y + 0.06 * (j + 1 < ny), z + 0.0355 + k * 0.075),
                      (0.12, 0.0575 * (2 if j + 1 < ny else 1), 0.0355), "brick")
    b.box("strap", (0, 0, z + courses * 0.075 / 2), (0.006, sy / 2 + 0.004, courses * 0.075 / 2 + 0.004), "white")
    return b.xml()


def _cement_bags(d: L.Box) -> str:
    """25 kg cement bags (about 60 x 40 x 12 cm) on a pallet, in a cross pattern."""
    sx, sy, sz = d.size
    b = _Body(d)
    z = _pallet_base(b, sx, sy)
    layers = int((sz - z) // 0.12)
    for k in range(layers):
        for i, x in enumerate((-sx / 4, sx / 4)):
            for j, y in enumerate((-sy / 4, sy / 4)):
                b.box(f"bag{k}_{i}{j}", (x, y, z + 0.06 + k * 0.12), (sx / 4 - 0.015, sy / 4 - 0.015, 0.055), "cement",
                      euler=f"0 0 {(k % 2) * 3}")
    return b.xml()


def _ibc(d: L.Box) -> str:
    """IBC container: white tank in a steel cage on a pallet."""
    sx, sy, sz = d.size
    b = _Body(d)
    z = _pallet_base(b, sx, sy)
    b.box("tank", (0, 0, (z + sz) / 2), (sx / 2 - 0.04, sy / 2 - 0.04, (sz - z) / 2 - 0.03), "tank")
    for k in range(5):                                    # cage: horizontal and vertical tubes
        zz = z + (k + 0.5) * (sz - z) / 5
        for side in (1, -1):
            b.bar(f"cage_x{k}{side}", (-sx / 2, side * sy / 2, zz), (sx / 2, side * sy / 2, zz), 0.012, "steel")
            b.bar(f"cage_y{k}{side}", (side * sx / 2, -sy / 2, zz), (side * sx / 2, sy / 2, zz), 0.012, "steel")
    for i, x in enumerate((-sx / 2, 0.0, sx / 2)):
        for side in (1, -1):
            b.bar(f"cage_v{i}{side}", (x, side * sy / 2, z), (x, side * sy / 2, sz), 0.012, "steel")
    b.box("valve", (sx / 2 + 0.04, 0, z + 0.08), (0.04, 0.06, 0.05), "black")
    return b.xml()


def _cable_drum(d: L.Box) -> str:
    """Wooden cable drum lying on its side (axis along y), with black cable wound on it."""
    sx, sy, sz = d.size
    b = _Body(d)
    r = sz / 2
    for side in (1, -1):
        b.rows.append(f'<geom name="{d.name}/flange{side}" type="cylinder" size="{r:.4g} 0.025" pos="0 {side * (sy / 2 - 0.025):.4g} {r:.4g}" '
                      f'euler="90 0 0" material="wood"/>')
    b.rows.append(f'<geom name="{d.name}/cable" type="cylinder" size="{0.75 * r:.4g} {sy / 2 - 0.05:.4g}" pos="0 0 {r:.4g}" euler="90 0 0" material="black"/>')
    return b.xml()


def _wheelbarrow(d: L.Box) -> str:
    """Wheelbarrow: tipped green tray, wheel in front (+x), two handles and legs at the rear."""
    sx, sy, _ = d.size
    b = _Body(d)
    b.box("tray", (0.05, 0, 0.55), (0.38, sy / 2 - 0.02, 0.14), "green", euler="0 -8 0")
    b.rows.append(f'<geom name="{d.name}/wheel" type="cylinder" size="0.19 0.045" pos="{sx / 2 - 0.19:.4g} 0 0.19" euler="90 0 0" material="black"/>')
    for side in (1, -1):
        b.bar(f"handle{side}", (sx / 2 - 0.2, side * 0.15, 0.25), (-sx / 2, side * 0.25, 0.62), 0.016, "steel")
        b.bar(f"leg{side}", (-sx / 4, side * 0.2, 0.0), (-sx / 4, side * 0.2, 0.42), 0.014, "steel")
    return b.xml()


def _toolbox(d: L.Box) -> str:
    sx, sy, sz = d.size
    b = _Body(d)
    b.box("box", (0, 0, sz / 2 - 0.03), (sx / 2, sy / 2, sz / 2 - 0.03), "toolred")
    b.box("lid_band", (0, 0, sz - 0.07), (sx / 2 + 0.003, sy / 2 + 0.003, 0.01), "black")
    b.bar("handle", (-sx / 4, 0, sz - 0.03), (sx / 4, 0, sz - 0.03), 0.012, "black")
    return b.xml()


def _cone(d: L.Box) -> str:
    """Traffic cone: square black foot, orange cone of stacked cylinders, white reflective band."""
    sx, _, sz = d.size
    b = _Body(d)
    b.box("foot", (0, 0, 0.015), (sx / 2, sx / 2, 0.015), "black")
    n = 6
    for k in range(n):
        r = (sx / 2 - 0.04) * (1 - k / n) + 0.02
        h = (sz - 0.03) / n
        mat = "white" if k == 3 else "orange"
        b.rows.append(f'<geom name="{d.name}/cone{k}" type="cylinder" size="{r:.4g} {h / 2:.4g}" pos="0 0 {0.03 + h * (k + 0.5):.4g}" material="{mat}"/>')
    return b.xml()


def _barrier(d: L.Box) -> str:
    """Yellow-and-black barrier board on two feet (the board along y)."""
    _, sy, sz = d.size
    b = _Body(d)
    n = 8
    for k in range(n):
        y = -sy / 2 + (k + 0.5) * sy / n
        b.box(f"board{k}", (0, y, sz - 0.12), (0.02, sy / (2 * n), 0.1), "yellow" if k % 2 == 0 else "black")
    for side in (1, -1):
        b.bar(f"post{side}", (0, side * (sy / 2 - 0.1), 0.05), (0, side * (sy / 2 - 0.1), sz), 0.02, "steel")
        b.box(f"foot{side}", (0, side * (sy / 2 - 0.1), 0.04), (0.25, 0.08, 0.04), "black")
    return b.xml()


def _formwork(d: L.Box) -> str:
    """Formwork panels (yellow framed plywood) leaning against a wall: the wall is at -x."""
    sx, sy, sz = d.size
    b = _Body(d)
    tilt = math.degrees(math.atan2(sx - 0.03, sz))
    for k in range(3):
        y = -sy / 2 + (k + 0.5) * sy / 3
        b.box(f"panel{k}", ((sx - 0.03) / 2 - 0.02 * k, y, sz / 2), (0.011, sy / 6 - 0.02, sz / 2), "formwork",
              euler=f"0 {-tilt:.4g} 0")
    return b.xml()


BUILDERS = {"brick_stack": _brick_stack, "cement_bags": _cement_bags, "ibc": _ibc, "cable_drum": _cable_drum,
            "wheelbarrow": _wheelbarrow, "toolbox": _toolbox, "cone": _cone, "site_barrier": _barrier, "formwork": _formwork,
            "staircase": _staircase, "slatted_chair": _slatted_chair, "mesh_fence": _mesh_fence, "trestle": _trestle,
            "pallet_on_edge": _pallet_on_edge, "radiator": _radiator}
# Every kind of distractor, with its size (front depth x, width y, height z) in its own frame.
# The older kinds of sim/scene.py have their LENGTH along x: `along_wall_yaw` turns them.
SIZES = {"brick_stack": (1.2, 0.8, 0.144 + 8 * 0.075), "cement_bags": (1.2, 0.8, 0.144 + 5 * 0.12),   # CONFIRM all of these
         "ibc": (1.2, 1.0, 1.16), "cable_drum": (0.9, 0.6, 0.9), "wheelbarrow": (1.4, 0.65, 0.7), "toolbox": (0.6, 0.3, 0.35),
         "cone": (0.38, 0.38, 0.75), "site_barrier": (0.5, 2.0, 1.0), "formwork": (0.45, 2.4, 2.5),
         "shelf": (1.0, 0.4, 1.8), "scaffold": (1.2, 0.1, 2.0), "railing": (1.5, 0.06, 1.0),
         "mesh_fence": FENCE_SIZE, "trestle": TRESTLE_SIZE, "pallet_on_edge": PALLET_EDGE_SIZE, "radiator": RADIATOR_SIZE,
         "slatted_chair": (0.45, 0.45, CHAIR_BACK_M), "staircase": (10 * STAIR_TREAD_M, STAIR_WIDTH_M, 10 * STAIR_RISER_M)}
LENGTH_ALONG_X = ("shelf", "scaffold", "railing")
KINDS = tuple(SIZES)


def make(kind: str, name: str, centre: tuple[float, float], front_yaw_deg: float) -> L.Box:
    """A distractor whose front faces `front_yaw_deg`; the older kinds are turned so that their
    length runs across that direction, like the newer ones."""
    yaw = front_yaw_deg + (90.0 if kind in LENGTH_ALONG_X else 0.0)
    return L.Box(name, kind, centre, SIZES[kind], yaw)


def front_size(kind: str) -> tuple[float, float]:
    """(depth along the front direction, width across it)."""
    sx, sy, _ = SIZES[kind]
    return (sy, sx) if kind in LENGTH_ALONG_X else (sx, sy)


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
