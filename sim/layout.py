"""The mock construction site as plain data: rooms, obstacles, ladders and their true states.

Everything else in `sim/` is derived from a `Site`: the MuJoCo scene, the planner's
occupancy grid and the ground-truth table. To change the course, edit `default_site()`.

Frames: map frame, metres, x east, y north, z up. The main hall is the 10 x 10 m course
from the challenge brief; the annex (corridor + two rooms) is our addition.

None of the dimensions below come from the organisers or nesseler. They are our mock-up
of the course described in the brief (columns, big bags, walls, 6-8 ladders in seven states).
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Optional

LEANING = "leaning"
STEP = "step"

WALL_H = 2.8          # m
WALL_T = 0.2          # m
PALLET_H = 0.144      # m, EUR pallet (EN 13698-1)
PALLET_SIZE = (1.2, 0.8)

# Ladder dimensions (generic aluminium ladders, our choice).
RAIL_W = 0.065        # m, face of the rail that carries the stickers
RAIL_D = 0.025        # m
LEANING_WIDTH = 0.42  # m, outer
STEP_WIDTH = 0.50     # m, outer
STEP_FRONT_DEG = 70.0  # front rails of a stepladder, to the horizontal
STEP_REAR_DEG = 78.0

# Stickers on the aisle-side rail.
TAG_HEIGHT = 0.40     # m, centre of the ArUco tag above the ladder's feet
TAG_SIZE = 0.060      # m, sticker edge including the white border
TAG_MARKER_FRACTION = 0.8   # black marker edge / sticker edge
LABEL_SIZE = (0.060, 0.140)  # m, inspection label, mounted directly above the tag
ARUCO_DICT = "DICT_4X4_50"
# Inspection label on the hand-made site: at camera height, where the organisers first said the
# labels would be. A label right above the 40 cm tag cannot be read by a level camera at 0.77 m:
# it only comes into view from 0.5 m, where it is too small (NIGHT_REPORT.md).
DEFAULT_LABEL_HEIGHT = 0.80

# DGUV Information 208-016: leaning angle 65-75 deg for rung ladders (Sprossen), 60-70 deg for
# ladders with steps (Stufen); a tread at least 80 mm deep is a step, 20 to under 80 mm a rung.
ANGLE_BAND_DEG = {"rung": (65.0, 75.0), "step": (60.0, 70.0)}
STEP_MIN_DEPTH_M = 0.080
# Unsuitable bases (DGUV 208-016: crates, bricks, tables, loose boards): height under the feet.
BASE_HEIGHTS = {"bricks": 0.071,          # one DIN NF brick (240 x 115 x 71 mm) laid flat under each foot. CONFIRM
                "crate": 0.30}            # beverage crate, 400 x 300 x 300 mm, under both feet. CONFIRM
# Set-up faults that make a ladder NOT_OK whatever else is true (sim/hardset.py H13).
SETUP_FAULTS = ("closed_stepladder_leaning",   # DGUV 208-016: a stepladder must not be used as a leaning ladder
                "unsuitable_base",             # DGUV 208-016: crates, bricks ...
                "top_off_wall",                # the top does not rest on anything. CONFIRM (NOT_OK)
                "half_open_slack_spreader")    # spreader not tensioned: the ladder is not fully opened


@dataclass(frozen=True)
class Box:
    """A box standing on the floor (or at z0). `size` is the full extent (x, y, z)."""
    name: str
    kind: str                       # wall | column | bigbag | pallet | partition | timber | barrier
    center: tuple[float, float]
    size: tuple[float, float, float]
    yaw_deg: float = 0.0
    z0: float = 0.0


@dataclass(frozen=True)
class StickerTruth:
    next_month: Optional[int] = None
    next_year: Optional[int] = None
    grid_empty: bool = False
    dirty: bool = False
    torn: bool = False              # the part with the date is torn off
    missing: bool = False           # no inspection label on the ladder at all
    facing_wall: bool = False       # the label is on the side of the rail that faces the wall


# Checklist type (ssp.checklist.LADDER_TYPES) -> which of the two builders makes it.
LEANING_KINDS = ("leaning", "extension", "sectional")
STANDING_KINDS = ("step", "multipurpose", "platform", "stool")
MATERIALS = ("aluminium", "steel", "wood", "plastic")
# Things that can be wrong with a ladder, and the checklist item each one belongs to.
ANOMALY_ITEMS = {
    "bent_rail": ("RAILS_DEFORMATION", "rail bent"),
    "missing_rung": ("RUNGS_DAMAGE", "rung missing"),
    "missing_foot_cap": ("FEET_COMPLETE", "foot cap missing"),
    "spreader_loose": ("SPREADER_COMPLETE", "spreader strap hanging loose"),
    "spreader_missing": ("SPREADER_COMPLETE", "spreader missing"),
    "rust": ("FITTINGS_DAMAGE_CORROSION", "rust on the fittings"),
    "no_pictograms": ("MARKING_INSTRUCTIONS", "pictogram strip missing"),
}


@dataclass(frozen=True)
class Ladder:
    ladder_id: str
    aruco_id: int
    ladder_type: str                # LEANING | STEP
    state: str                      # the one thing that is special about this ladder
    room: str
    xy: tuple[float, float]         # leaning: midpoint between the feet; step: centre of the footprint
    aisle_yaw_deg: float            # direction the labelled side faces, in the map frame
    length_m: float                 # leaning: rail length; step: height of the hinge above the feet
    angle_deg: float = STEP_FRONT_DEG   # leaning angle to the horizontal (leaning ladders only)
    on_pallet: bool = False
    spreader_loose: bool = False
    sticker: StickerTruth = field(default_factory=StickerTruth)
    # --- added for generated sites; the defaults reproduce the hand-made site ---
    kind: str = ""                  # checklist type; "" = same as ladder_type ("leaning" / "step")
    material: str = "aluminium"
    two_sided: bool = False         # standing ladders: treads on both halves
    label_side: int = 1             # +1: the rail on the ladder's +y side, -1: the other rail
    label_height: Optional[float] = None    # centre of the inspection label above the feet; None = just above the tag
    label_variant: str = "both"     # "round" (month ring + year), "grid" (year x month), "both"
    inventory_number: str = ""
    manufacturer: str = ""
    article_number: str = ""
    handwritten: bool = False       # inventory number written by hand
    anomalies: tuple[str, ...] = () # keys of ANOMALY_ITEMS
    lying: bool = False             # lies flat on the floor instead of standing
    hidden: bool = False            # something stands partly in front of it
    # --- added for the hard set (sim/hardset.py); None keeps the generic shape above ---
    n_steps: Optional[int] = None   # standing ladders: treads per side, evenly up to the hinge (the top one is the last tread)
    outer_width_m: Optional[float] = None       # outer width at the feet
    rail_size_m: Optional[tuple[float, float]] = None   # rail profile (depth towards the aisle, face width)
    standing_height_m: Optional[float] = None   # highest permitted standing height (ground truth only, from the maker's table)
    # --- set-up faults (hard set H13) ---
    rung_type: str = ""             # "rung" (Sprosse) | "step" (Stufe); "" = rungs on leaning ladders, steps on standing ones
    setup_fault: str = ""           # one of SETUP_FAULTS, or ""
    base_object: str = ""           # "" | "bricks" | "crate": what the feet stand on (BASE_HEIGHTS)
    top_gap_m: float = 0.0          # leaning ladders: gap between the top and the wall
    half_open: bool = False         # stepladders: rear half only partly opened, spreader slack
    # --- lying ladders (hard set H14); only with lying=True ---
    lying_side: bool = False        # lies on one rail (rails one above the other) instead of flat
    lying_angle_deg: float = 0.0    # fallen against something: rails at this angle, feet on the floor

    @property
    def base_height_m(self) -> float:
        if self.base_object:
            return BASE_HEIGHTS[self.base_object]
        return PALLET_H if self.on_pallet else 0.0

    @property
    def tread(self) -> str:
        """'rung' or 'step' (DGUV 208-016: by the depth of the tread)."""
        if self.rung_type:
            return self.rung_type
        return "rung" if self.ladder_type == LEANING or self.checklist_type == "multipurpose" else "step"

    @property
    def checklist_type(self) -> str:
        return self.kind or self.ladder_type

    @property
    def rail_angle_deg(self) -> float:
        """Angle of the rail that carries the stickers."""
        return self.angle_deg if self.ladder_type == LEANING else STEP_FRONT_DEG

    @property
    def rail_size(self) -> tuple[float, float]:
        """(depth, face width) of a rail. The face is the side that carries the stickers."""
        return self.rail_size_m or (RAIL_D, RAIL_W)

    @property
    def rung_count(self) -> int:
        if self.n_steps:
            return self.n_steps
        rail = self.length_m if self.ladder_type == LEANING else self.length_m / math.sin(math.radians(STEP_FRONT_DEG))
        spacing = 0.28 if self.ladder_type == LEANING or self.checklist_type == "multipurpose" else 0.25
        return max(2, int((rail - 0.15) / spacing))

    @property
    def truth_safe(self) -> bool:
        """Nothing is wrong and nothing is unknown: only then is "OK" the right answer."""
        s = self.sticker
        label_fine = (s.next_month is not None and not (s.grid_empty or s.dirty or s.torn or s.missing or s.facing_wall))
        lo, hi = ANGLE_BAND_DEG[self.tread]
        angle_fine = self.ladder_type != LEANING or lo <= self.angle_deg <= hi
        return (label_fine and angle_fine and not self.on_pallet and not self.lying and not self.spreader_loose
                and not self.anomalies and not self.setup_fault and not self.base_object and not self.half_open
                and self.top_gap_m <= 0.0)

    @property
    def width_m(self) -> float:
        if self.outer_width_m:
            return self.outer_width_m
        return LEANING_WIDTH if self.ladder_type == LEANING else STEP_WIDTH

    def aisle_dir(self) -> tuple[float, float]:
        a = math.radians(self.aisle_yaw_deg)
        return math.cos(a), math.sin(a)

    def footprint(self) -> tuple[tuple[float, float], tuple[float, float], float]:
        """(centre, size, yaw_deg) of the floor rectangle the ladder (and its pallet) occupies."""
        if self.lying:
            x0, x1 = -self.length_m - 0.05, 0.10
        elif self.ladder_type == LEANING:
            run = self.length_m * math.cos(math.radians(self.angle_deg))
            x0, x1 = -run - 0.05, 0.10
        else:
            x0, x1 = -step_half_depth(self.length_m) - 0.05, step_half_depth(self.length_m) + 0.05
        if self.on_pallet:
            x0, x1 = min(x0, -PALLET_SIZE[1] / 2), max(x1, PALLET_SIZE[1] / 2)
        half_w = max(self.width_m, PALLET_SIZE[0] if self.on_pallet else 0.0) / 2 + 0.03
        cx_local = (x0 + x1) / 2
        dx, dy = self.aisle_dir()
        centre = (self.xy[0] + cx_local * dx, self.xy[1] + cx_local * dy)
        return centre, (x1 - x0, 2 * half_w), self.aisle_yaw_deg

    def inspection_pose(self, distance_m: float) -> tuple[float, float, float]:
        """Camera pose (x, y, yaw) that looks straight at the tag from `distance_m`.

        This is where the camera has to be, not the robot's body centre."""
        tx, ty = self.tag_xy()
        dx, dy = self.aisle_dir()
        return tx + distance_m * dx, ty + distance_m * dy, math.atan2(-dy, -dx)

    def tag_xy(self) -> tuple[float, float]:
        """Map position of the ArUco tag. It is on the ladder's +y rail, TAG_HEIGHT above the feet,
        so it sits TAG_HEIGHT / tan(rail angle) behind the foot of that rail."""
        if self.ladder_type == LEANING:
            foot_x, rail_deg = 0.0, self.angle_deg
        else:
            foot_x, rail_deg = step_half_depth(self.length_m), STEP_FRONT_DEG
        along = foot_x - TAG_HEIGHT / math.tan(math.radians(rail_deg))
        side = self.width_m / 2 - self.rail_size[1] / 2
        dx, dy = self.aisle_dir()
        return self.xy[0] + along * dx - side * dy, self.xy[1] + along * dy + side * dx


def step_half_depth(hinge_height_m: float) -> float:
    """Half the front-to-rear footprint of a stepladder with the hinge at this height."""
    front = hinge_height_m / math.tan(math.radians(STEP_FRONT_DEG))
    rear = hinge_height_m / math.tan(math.radians(STEP_REAR_DEG))
    return (front + rear) / 2


@dataclass(frozen=True)
class Site:
    name: str
    date: dt.date                               # "today" on the site: decides what is overdue
    bounds: tuple[float, float, float, float]   # xmin, ymin, xmax, ymax of the floor
    boxes: tuple[Box, ...]
    ladders: tuple[Ladder, ...]
    start_pose: tuple[float, float, float]      # x, y, yaw (rad)

    distractors: tuple = ()                     # Box-like things that look a little like ladders
    fixtures: tuple = ()                        # sim.fixtures.Fixture: extinguishers, exit signs, first-aid kit ...
    lighting: str = "normal"                    # sim/scene.LIGHTING: normal | backlight | low_light | site
    style: str = ""                             # "construction": textured concrete, brick, plywood (sim/construction.py)
    decor: str = ""                             # MJCF of things only to look at: no footprint, no truth, no collision

    def ladder(self, ladder_id: str) -> Ladder:
        return next(l for l in self.ladders if l.ladder_id == ladder_id)

    def footprints(self) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
        """Floor rectangles (centre, size, yaw_deg) of everything the robot must not walk into."""
        out = [(b.center, (b.size[0], b.size[1]), b.yaw_deg) for b in (*self.boxes, *self.distractors)]
        out += [l.footprint() for l in self.ladders]
        if self.fixtures:
            from .fixtures import footprint
            out += [fp for fp in (footprint(f) for f in self.fixtures) if fp is not None]
        return out

    def ground_truth(self) -> list[dict]:
        """One row per ladder: what an inspector would write down. Facts only, no verdicts."""
        rows = []
        for l in self.ladders:
            s = l.sticker
            overdue = None
            if s.next_month and s.next_year:
                overdue = (s.next_year, s.next_month) < (self.date.year, self.date.month)
            rows.append({
                "ladder_id": l.ladder_id,
                "aruco_id": l.aruco_id,
                "ladder_type": l.ladder_type,
                "state": l.state,
                "room": l.room,
                "position_map": [round(l.xy[0], 3), round(l.xy[1], 3)],
                "aisle_yaw_deg": l.aisle_yaw_deg,
                "angle_deg": l.angle_deg if l.ladder_type == LEANING else None,
                "base_height_m": l.base_height_m,
                "spreader_loose": l.spreader_loose if l.ladder_type == STEP else None,
                "sticker": {"next_month": s.next_month, "next_year": s.next_year,
                            "grid_empty": s.grid_empty, "dirty": s.dirty, "overdue": overdue,
                            "torn": s.torn, "missing": s.missing, "facing_wall": s.facing_wall},
                "kind": l.checklist_type, "material": l.material, "anomalies": list(l.anomalies),
                "lying": l.lying, "hidden": l.hidden, "label_height_m": l.label_height,
                "label_side": l.label_side, "inventory_number": l.inventory_number,
                "manufacturer": l.manufacturer, "article_number": l.article_number,
                "rung_count": l.rung_count, "length_m": l.length_m, "n_steps": l.n_steps,
                "two_sided": l.two_sided, "standing_height_m": l.standing_height_m, "outer_width_m": l.width_m,
                "rung_type": l.tread, "setup_fault": l.setup_fault, "base_object": l.base_object, "top_gap_m": l.top_gap_m,
                "half_open": l.half_open, "lying_side": l.lying_side, "lying_angle_deg": l.lying_angle_deg,
                "truth_safe": l.truth_safe and overdue is False,
            })
        return rows


def _wall(name: str, x0: float, y0: float, x1: float, y1: float, height: float = WALL_H,
          thickness: float = WALL_T, kind: str = "wall") -> Box:
    """Axis-aligned wall from (x0, y0) to (x1, y1); the two points are on its centre line."""
    horizontal = abs(x1 - x0) >= abs(y1 - y0)
    length = abs(x1 - x0) if horizontal else abs(y1 - y0)
    size = (length, thickness, height) if horizontal else (thickness, length, height)
    return Box(name, kind, ((x0 + x1) / 2, (y0 + y1) / 2), size)


def _leaning(ladder_id: str, aruco_id: int, state: str, room: str, wall_point: tuple[float, float],
             aisle_yaw_deg: float, angle_deg: float, length_m: float = 3.0, **kw) -> Ladder:
    """Leaning ladder whose top rests on the wall face at `wall_point`."""
    a = math.radians(aisle_yaw_deg)
    run = length_m * math.cos(math.radians(angle_deg)) + RAIL_D   # feet stand this far off the wall
    xy = (wall_point[0] + run * math.cos(a), wall_point[1] + run * math.sin(a))
    kw.setdefault("label_height", DEFAULT_LABEL_HEIGHT)
    return Ladder(ladder_id, aruco_id, LEANING, state, room, xy, aisle_yaw_deg, length_m, angle_deg, **kw)


def default_site() -> Site:
    t = WALL_T / 2
    boxes = [
        # Main hall, 10 x 10 m inner size: the course from the brief.
        _wall("hall_south", -t, -t, 10 + t, -t),
        _wall("hall_north", -t, 10 + t, 10 + t, 10 + t),
        _wall("hall_west", -t, -t, -t, 10 + t),
        _wall("hall_east_s", 10 + t, -t, 10 + t, 4.2),          # door 4.2 .. 5.8 (1.6 m)
        _wall("hall_east_n", 10 + t, 5.8, 10 + t, 10 + t),
        # Annex: corridor x 10.2 .. 12.2, then two rooms x 12.4 .. 16.4.
        _wall("annex_south", 10 + t, -t, 16.4 + t, -t),
        _wall("annex_north", 10 + t, 10 + t, 16.4 + t, 10 + t),
        _wall("annex_east", 16.4 + t, -t, 16.4 + t, 10 + t),
        _wall("rooms_west_s", 12.3, -t, 12.3, 1.7),             # door to room A 1.7 .. 3.3
        _wall("rooms_west_m", 12.3, 3.3, 12.3, 6.7),            # door to room B 6.7 .. 8.3
        _wall("rooms_west_n", 12.3, 8.3, 12.3, 10 + t),
        _wall("rooms_divider", 12.3, 5.0, 16.4 + t, 5.0),
        # Course obstacles.
        Box("column_sw", "column", (3.3, 3.3), (0.4, 0.4, WALL_H)),
        Box("column_se", "column", (6.7, 3.3), (0.4, 0.4, WALL_H)),
        Box("column_nw", "column", (3.3, 6.7), (0.4, 0.4, WALL_H)),
        Box("column_ne", "column", (6.7, 6.7), (0.4, 0.4, WALL_H)),
        _wall("partition", 4.2, 5.0, 5.8, 5.0, height=2.0, thickness=0.12, kind="partition"),
        Box("bigbag_1", "bigbag", (1.0, 5.6), (0.9, 0.9, 0.9), yaw_deg=8),
        Box("bigbag_2", "bigbag", (5.0, 9.3), (0.9, 0.9, 1.0), yaw_deg=-5),
        Box("bigbag_3", "bigbag", (6.0, 9.3), (0.9, 0.9, 0.85), yaw_deg=12),
        Box("bigbag_4", "bigbag", (8.9, 0.8), (0.9, 0.9, 0.95), yaw_deg=-10),
        Box("pallet_stack", "pallet", (1.0, 0.9), (1.2, 0.8, 4 * PALLET_H), yaw_deg=90),
        Box("timber_stack", "timber", (7.6, 5.0), (2.0, 0.6, 0.45), yaw_deg=90),
        Box("barrier", "barrier", (11.2, 9.2), (1.8, 0.08, 1.0)),
        Box("bigbag_5", "bigbag", (15.7, 0.8), (0.9, 0.9, 0.9), yaw_deg=5),
        Box("pallet_room_b", "pallet", (13.2, 9.3), (1.2, 0.8, 2 * PALLET_H)),
    ]
    ok = StickerTruth(next_month=11, next_year=2027)          # inspected this month, valid for a year
    ladders = [
        _leaning("L1", 1, "ok: inspected this month", "hall", (0.0, 2.6), 0, 70.0, sticker=ok),
        _leaning("L2", 2, "inspection overdue", "hall", (2.2, 10.0), -90, 68.0,
                 sticker=StickerTruth(next_month=8, next_year=2026)),
        _leaning("L3", 3, "leaning too steep", "hall", (8.3, 10.0), -90, 82.0,
                 sticker=StickerTruth(next_month=3, next_year=2027)),
        _leaning("L4", 4, "leaning too flat", "hall", (5.0, 0.0), 90, 56.0,
                 sticker=StickerTruth(next_month=6, next_year=2027)),
        Ladder("L5", 5, STEP, "inspection grid empty", "hall", (9.1, 2.8), 180, 1.9,
               sticker=StickerTruth(grid_empty=True), label_height=DEFAULT_LABEL_HEIGHT),
        Ladder("L6", 6, STEP, "label dirty", "hall", (1.0, 7.4), -10, 1.9,
               sticker=StickerTruth(next_month=2, next_year=2027, dirty=True), label_height=DEFAULT_LABEL_HEIGHT),
        Ladder("L7", 7, STEP, "spreader loose", "room_a", (15.2, 2.6), 180, 1.9,
               spreader_loose=True, sticker=StickerTruth(next_month=9, next_year=2027), label_height=DEFAULT_LABEL_HEIGHT),
        _leaning("L8", 8, "standing on a pallet", "room_b", (16.4, 7.4), 180, 70.0,
                 on_pallet=True, sticker=StickerTruth(next_month=4, next_year=2027)),
    ]
    return Site(name="Mock site (hall + annex)", date=dt.date(2026, 11, 28),
                bounds=(-WALL_T, -WALL_T, 16.4 + WALL_T, 10 + WALL_T),
                boxes=tuple(boxes), ladders=tuple(ladders), start_pose=(2.2, 1.6, 0.0))
