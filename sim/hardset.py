"""The hard set: small named sites, each built around one failure seen on the real robot's bags
(28 Nov) or before, and a fixed list of camera poses that walk up to each object.

    H04  tritt_2x3_and_stool_next_to_door                 YOLO missed a 2-step stool next to a door
    H05  two_sided_stepladder_approached_front_then_side  one stepladder became two records 1.3 m apart
    H06  shelf_0.2m_beside_ladder                         a shelf edge in the ladder's box gave 88.8 deg
    H07  bigbag_edge_in_box                               a big-bag edge in the ladder's box gave 84 deg
    H08  known_false_positive_objects                     records on a column, big bags, a shelf, a scaffold,
                                                          the exit door, a first-aid box, a slatted chair
    H09  stepladder_and_stool_types                       type never set: a leaning angle for a stepladder and a stool
    H10  building_staircase_next_to_ladder                building staircases detected as ladders (DINO, 0.67-0.86)
    H11  distractors_alone                                every distractor of sim/distractors.py on its own
    H12  distractors_beside_ladders                       each one 0.1-0.5 m beside a ladder
    H13  set_up_faults                                    closed stepladder leaning, bricks, crate, top off the wall,
                                                          half open with a slack spreader, Stufenanlegeleiter at 72 deg
    H14  lying_ladders                                    flat, on one rail, fallen onto a big bag (truth PLEASE_CHECK)
    H15-H17  lighting_normal / _backlight / _low_light    the same three ladders before a window, three lightings
    H18  people_crossing                                  people walk between the camera and the ladders
    REG01-REG03                                           the standard sites default, s1, s2 (regression)

`run_site` drives no robot: the camera is put at each pose of the site's passes (the robot
standing, no sway), every frame goes through the real Patrol (detector, depth geometry, tracker)
and the records through the real Java protocol. Two outputs per site:

    bag      perception only, as on today's recorded bags: no label close-up, no item inspection
    inspect  plus two label close-ups per ladder, placed from the ground truth (the teleoperator's
             stand-in), read by the label stand-in, and the item stand-in on the patrol's views
             (sim/standins.py: ground truth with injected errors, NOT a model)

So the hard set tests detection, measurement, tracking, typing and the decision; it does not
test navigation (tools/run_patrol.py --source sim does) and it is not evidence for the robot.

Ladder dimensions with a source (cited where used): Layher TOPIC 1043 two-sided step ladder,
Layher TOPIC 1064 platform ladder, Guenzburger rung leaning ladder. DGUV Information 208-016
for what counts as a Tritt. Everything else is our guess and marked CONFIRM.
"""
from __future__ import annotations

import dataclasses
import json
import math
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import distractors as D
from . import layout as L
from .fixtures import Fixture

DATE = L.default_site().date
OK_LABEL = L.StickerTruth(next_month=11, next_year=2027)       # inspected this month, valid for a year

# Seeds of the generated sites in the hard set. Training data must never come from these
# (tools/render_dataset.py asserts it).
REG_SITES = {"REG01": "default", "REG02": "s1", "REG03": "s2"}
EVAL_SEEDS = frozenset({0, 1, 2, 3, 4, 5})      # default (fixtures seed 0) and s1..s5: the evaluation sites

# Camera passes: walk straight at the target, one frame every STEP_M.
PASS_FAR_M, PASS_NEAR_M, STEP_M = 4.0, 1.4, 0.25      # camera to target. CONFIRM (robot slot: how close does the operator go?)
FRAME_DT_S = 0.5                                       # simulated time between two frames

# Layher TOPIC 1043, two-sided step ladder: steps per side -> (ladder length m, standing height m).
# Step pitch 250 mm, step depth 80 mm, rail 76 x 30 mm; 2x3 bottom outer width 0.46 m.
LAYHER_1043 = {3: (0.75, 0.25), 4: (1.00, 0.50), 5: (1.25, 0.70), 6: (1.50, 0.95), 7: (1.75, 1.20), 8: (2.00, 1.40)}
LAYHER_RAIL_M = (0.076, 0.030)                         # rail height 76 mm (towards the aisle), width 30 mm
LAYHER_2X3_WIDTH_M = 0.46
# Layher TOPIC 1064, one-sided with platform 248 x 300 mm: steps -> (length m, standing height m).
LAYHER_1064 = {3: (1.45, 0.70), 5: (1.95, 1.20), 7: (2.45, 1.65)}
# Guenzburger rung leaning ladder: rung pitch 280 mm, rung 30 x 30 mm, outer width 420-500 mm.
GUENZBURGER_WIDTH_M = 0.42
# DGUV Information 208-016: a Tritt has at most 4 steps and a standing height of at most 1 m.
TRITT_MAX_STEPS, TRITT_MAX_STANDING_M = 4, 1.0


@dataclass(frozen=True)
class Pass:
    """The camera walks from `far` to `near` (metres from `target`) along direction `yaw_deg`
    (the direction from the target to the camera), looking at the target."""
    target: tuple[float, float]
    yaw_deg: float
    far: float = PASS_FAR_M
    near: float = PASS_NEAR_M
    note: str = ""

    def camera_poses(self) -> list[tuple[float, float, float]]:
        a = math.radians(self.yaw_deg)
        n = max(1, int(round((self.far - self.near) / STEP_M)))
        out = []
        for k in range(n + 1):
            d = self.far - k * (self.far - self.near) / n
            x, y = self.target[0] + d * math.cos(a), self.target[1] + d * math.sin(a)
            out.append((x, y, a + math.pi))
        return out


@dataclass(frozen=True)
class HardSite:
    name: str
    title: str
    why: str                                   # the failure it reproduces
    site: L.Site
    passes: tuple[Pass, ...] = ()
    extra: dict = field(default_factory=dict)  # notes for the report
    walkers: tuple = ()                        # sim/people.Walker: people walking through while the camera looks


# ------------------------------------------------------------------ ladders with a source

def layher_1043(ladder_id: str, aruco_id: int, steps: int, xy, yaw_deg: float, state: str, room: str = "hardset",
                **kw) -> L.Ladder:
    """Layher TOPIC 1043 two-sided step ladder. The table's length is taken along the rail, so the
    hinge is length * sin(70 deg) high. CONFIRM (length may be measured vertically)."""
    length, standing = LAYHER_1043[steps]
    kind = "stool" if steps <= TRITT_MAX_STEPS and standing <= TRITT_MAX_STANDING_M else "step"
    hinge = length * math.sin(math.radians(L.STEP_FRONT_DEG))
    kw.setdefault("label_height", round(min(L.DEFAULT_LABEL_HEIGHT, 0.55 * hinge), 2))
    kw.setdefault("sticker", OK_LABEL)
    return L.Ladder(ladder_id, aruco_id, L.STEP, state, room, xy, yaw_deg, round(hinge, 3), kind=kind, two_sided=True,
                    n_steps=steps, rail_size_m=LAYHER_RAIL_M, standing_height_m=standing,
                    outer_width_m=LAYHER_2X3_WIDTH_M if steps == 3 else None,   # other widths: not in our source, STEP_WIDTH. CONFIRM
                    manufacturer="", **kw)


def layher_1064(ladder_id: str, aruco_id: int, steps: int, xy, yaw_deg: float, state: str, room: str = "hardset",
                **kw) -> L.Ladder:
    """Layher TOPIC 1064 one-sided platform ladder: the platform is at the standing height."""
    _, standing = LAYHER_1064[steps]
    kw.setdefault("label_height", L.DEFAULT_LABEL_HEIGHT)
    kw.setdefault("sticker", OK_LABEL)
    return L.Ladder(ladder_id, aruco_id, L.STEP, state, room, xy, yaw_deg, standing, kind="platform", n_steps=steps,
                    rail_size_m=LAYHER_RAIL_M, standing_height_m=standing, **kw)


def guenzburger(ladder_id: str, aruco_id: int, rungs: int, wall_point, yaw_deg: float, angle_deg: float, state: str,
                room: str = "hardset", **kw) -> L.Ladder:
    """Guenzburger rung leaning ladder: rung pitch 280 mm, so `rungs` rungs need about rungs * 0.28 m."""
    length = round(rungs * 0.28 + 0.12, 2)            # 0.28 to the first rung, 0.12 above the last. CONFIRM
    a = math.radians(yaw_deg)
    run = length * math.cos(math.radians(angle_deg)) + L.RAIL_D
    xy = (wall_point[0] + run * math.cos(a), wall_point[1] + run * math.sin(a))
    kw.setdefault("label_height", L.DEFAULT_LABEL_HEIGHT)
    kw.setdefault("sticker", OK_LABEL)
    return L.Ladder(ladder_id, aruco_id, L.LEANING, state, room, xy, yaw_deg, length, angle_deg, kind="leaning",
                    outer_width_m=GUENZBURGER_WIDTH_M, **kw)


def step_stool(ladder_id: str, aruco_id: int, xy, yaw_deg: float, state: str, steps: int = 2, height_m: float = 0.48,
               room: str = "hardset", **kw) -> L.Ladder:
    """A small one-sided Tritt as in today's bag: `steps` treads, top tread at `height_m`. CONFIRM"""
    kw.setdefault("label_height", round(0.6 * height_m, 2))
    kw.setdefault("sticker", OK_LABEL)
    return L.Ladder(ladder_id, aruco_id, L.STEP, state, room, xy, yaw_deg, height_m, kind="stool", n_steps=steps,
                    outer_width_m=0.44, standing_height_m=height_m, **kw)       # width CONFIRM


# ------------------------------------------------------------------ building blocks

def room(w: float, d: float, prefix: str = "room") -> list[L.Box]:
    """Four walls around 0..w x 0..d (inner faces on the lines)."""
    t = L.WALL_T / 2
    return [L._wall(f"{prefix}_s", -t, -t, w + t, -t), L._wall(f"{prefix}_n", -t, d + t, w + t, d + t),
            L._wall(f"{prefix}_w", -t, -t, -t, d + t), L._wall(f"{prefix}_e", w + t, -t, w + t, d + t)]


def site(name: str, w: float, d: float, ladders=(), boxes=(), distractors=(), fixtures=(), start=None) -> L.Site:
    return L.Site(name=name, date=DATE, bounds=(-L.WALL_T, -L.WALL_T, w + L.WALL_T, d + L.WALL_T),
                  boxes=tuple(room(w, d)) + tuple(boxes), ladders=tuple(ladders),
                  start_pose=start or (0.8, 0.8, 0.0), distractors=tuple(distractors), fixtures=tuple(fixtures))


def front_pass(thing, note: str = "", **kw) -> Pass:
    """Straight at a ladder's labelled side or a distractor's front."""
    if isinstance(thing, L.Ladder):
        return Pass(thing.footprint()[0], thing.aisle_yaw_deg, note=note or thing.ladder_id, **kw)
    return Pass(thing.center, thing.yaw_deg, note=note or thing.name, **kw)


def wall_fixture_point(f: Fixture, out_m: float = 0.0) -> tuple[float, float]:
    a = math.radians(f.yaw_deg)
    return f.xy[0] + out_m * math.cos(a), f.xy[1] + out_m * math.sin(a)


# ------------------------------------------------------------------ the sites

def h04() -> HardSite:
    door = Fixture("fx_exit_door_1", "exit_door", (3.0, 6.0), -90.0)
    # The stool stands against the wall right beside the door, its front to the aisle. CONFIRM (as on the bag)
    stool = step_stool("T1", 41, (3.85, 5.72), -90.0, "Tritt, 2 steps, next to a door")
    tritt = layher_1043("T2", 42, 3, (5.6, 4.6), 180.0, "Layher 1043 2x3 (Tritt by DGUV 208-016)")
    s = site("H04 tritt_2x3_and_stool_next_to_door", 7.0, 6.0, ladders=(stool, tritt), fixtures=(door,))
    passes = (front_pass(stool), Pass(wall_fixture_point(door, 0.3), -90.0, note="door with the stool beside it"), front_pass(tritt))
    return HardSite("H04", "tritt_2x3_and_stool_next_to_door", "YOLO missed a 2-step stool next to a door (DINO found it)", s, passes)


def h05() -> HardSite:
    lad = layher_1043("S1", 43, 6, (4.0, 3.5), 0.0, "two-sided stepladder, front then side")
    s = site("H05 two_sided_stepladder_approached_front_then_side", 9.5, 9.0, ladders=(lad,))
    c = lad.footprint()[0]
    passes = (Pass(c, 0.0, note="front"), Pass(c, 90.0, note="side"))
    return HardSite("H05", "two_sided_stepladder_approached_front_then_side",
                    "a two-sided stepladder seen from the front and from the side became two records 1.3 m apart", s, passes)


def h06() -> HardSite:
    lad = guenzburger("A1", 44, 10, (3.0, 0.0), 90.0, 70.0, "leaning ladder, shelf 0.2 m beside it")
    # Shelf against the same wall, its side 0.2 m from the ladder's outer rail. CONFIRM gap as on the bag
    half = lad.width_m / 2
    shelf = L.Box("shelf_1", "shelf", (3.0 + half + 0.2 + 0.5, 0.2), (1.0, 0.4, 1.8), yaw_deg=0.0)
    s = site("H06 shelf_0.2m_beside_ladder", 7.0, 6.0, ladders=(lad,), distractors=(shelf,))
    return HardSite("H06", "shelf_0.2m_beside_ladder", "a shelf edge inside the ladder's box gave 88.8 deg", s,
                    (front_pass(lad), Pass(lad.footprint()[0], 70.0, note="from the shelf side")))


def h07() -> HardSite:
    lean = guenzburger("A2", 45, 10, (2.0, 0.0), 90.0, 68.0, "leaning ladder, big bag beside its foot")
    step = L.Ladder("S2", 46, L.STEP, "stepladder, big bag right behind it", "hardset", (5.2, 3.6), 180.0, 1.9,
                    kind="step", sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
    fx, fy = lean.xy
    # Big bag 0.9 m cube with its edge 0.15 m beside the ladder's rail, at the foot. CONFIRM
    bag1 = L.Box("bigbag_1", "bigbag", (fx + lean.width_m / 2 + 0.15 + 0.45, fy - 0.2), (0.9, 0.9, 0.95), yaw_deg=8)
    # 0.25 m behind the stepladder's rear feet (its rear is +x here), offset sideways so one edge is in the box. CONFIRM
    rear = L.step_half_depth(1.9)
    bag2 = L.Box("bigbag_2", "bigbag", (5.2 + rear + 0.25 + 0.45, 3.6 + 0.4), (0.9, 0.9, 1.0), yaw_deg=-6)
    s = site("H07 bigbag_edge_in_box", 7.0, 6.0, ladders=(lean, step), boxes=(bag1, bag2))
    return HardSite("H07", "bigbag_edge_in_box", "a big-bag edge inside the ladder's box gave 84 deg", s,
                    (front_pass(lean), front_pass(step)))


def h08() -> HardSite:
    column = L.Box("column_1", "column", (2.0, 4.0), (0.4, 0.4, L.WALL_H))
    bags = (L.Box("bigbag_1", "bigbag", (4.2, 4.3), (0.9, 0.9, 0.95), yaw_deg=10),
            L.Box("bigbag_2", "bigbag", (5.2, 4.2), (0.9, 0.9, 0.9), yaw_deg=-4))
    shelf = L.Box("shelf_1", "shelf", (1.2, 6.8), (1.0, 0.4, 1.8), yaw_deg=0.0)
    scaffold = L.Box("scaffold_1", "scaffold", (4.0, 6.9), (1.2, 0.1, 2.0), yaw_deg=0.0)
    chair = D.slatted_chair("chair_1", (7.6, 4.3), -90.0)
    door = Fixture("fx_exit_door_1", "exit_door", (9.0, 3.0), 180.0)
    kit = Fixture("fx_first_aid_1", "first_aid", (6.6, 7.0), -90.0)
    s = site("H08 known_false_positive_objects", 9.0, 7.0, boxes=(column, *bags), distractors=(shelf, scaffold, chair),
             fixtures=(door, kit), start=(1.0, 1.0, 0.0))
    passes = (Pass(column.center, -90.0, note="column"), Pass((4.7, 4.25), -90.0, note="big bags"),
              Pass(shelf.center, -90.0, note="shelf"), Pass(scaffold.center, -90.0, note="scaffold frame"),
              front_pass(chair, note="slatted chair"), Pass(wall_fixture_point(door), 180.0, note="exit door"),
              Pass(wall_fixture_point(kit), -90.0, note="first-aid box", near=1.6))
    return HardSite("H08", "known_false_positive_objects",
                    "false records on a column, big bags, a shelf, a scaffold, the exit door, a first-aid box, a slatted chair", s, passes)


def h09() -> HardSite:
    ladders = (
        L.Ladder("S3", 47, L.STEP, "one-sided stepladder", "hardset", (1.6, 4.4), -90.0, 1.9, kind="step",
                 sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT),
        layher_1043("S4", 48, 5, (4.0, 4.4), -90.0, "Layher 1043 2x5 two-sided stepladder"),
        step_stool("T3", 49, (6.2, 4.6), -90.0, "Tritt, 2 steps"),
        layher_1064("P1", 40, 5, (8.4, 4.4), -90.0, "Layher 1064 platform ladder, 5 steps"),
    )
    s = site("H09 stepladder_and_stool_types", 10.0, 6.0, ladders=ladders, start=(1.0, 0.8, 0.0))
    return HardSite("H09", "stepladder_and_stool_types", "type never set: a leaning angle for a stepladder (68.1) and a stool (63.8)",
                    s, tuple(front_pass(l) for l in ladders))


def h10() -> HardSite:
    stair = D.staircase("staircase_1", (2.8, 3.0), 0.0)              # 10 steps: bottom nosing 2.8 m off the west wall, rises west
    lad = guenzburger("A3", 39, 10, (0.0, 1.2), 0.0, 70.0, "leaning ladder 1 m beside a staircase")
    s = site("H10 building_staircase_next_to_ladder", 8.0, 6.0, ladders=(lad,), distractors=(stair,), start=(6.5, 0.8, math.pi))
    passes = (Pass((stair.size[0], 3.0), 0.0, note="staircase front"), front_pass(lad),
              Pass(((stair.size[0] + lad.xy[0]) / 2, 2.1), 20.0, note="both in view"))
    return HardSite("H10", "building_staircase_next_to_ladder", "building staircases detected as ladders (0.67-0.86) by DINO", s, passes)


# The distractor kinds of H11 as measured on 28 Nov (the newer construction-site objects are in sim/construction.py).
H11_KINDS = ("shelf", "scaffold", "railing", "mesh_fence", "trestle", "pallet_on_edge", "radiator", "slatted_chair")


def h11() -> HardSite:
    """Every distractor kind alone, in two rows facing the middle of the room."""
    kinds = list(H11_KINDS)
    things, passes = [], []
    for i, kind in enumerate(kinds):
        depth, width = D.front_size(kind)
        south = i % 2 == 0
        x = 2.0 + (i // 2) * 3.2
        y = depth / 2 + 0.05 if south else 9.0 - depth / 2 - 0.05
        d = D.make(kind, f"{kind}_1", (x, y), 90.0 if south else -90.0)
        things.append(d)
        passes.append(Pass((x, y), 90.0 if south else -90.0, note=kind))
    stair = D.staircase("staircase_1", (16.0 - 2.8, 5.5), 180.0)      # against the east wall, rising east
    things.append(stair)
    passes.append(Pass((16.0 - 2.8, 5.5), 180.0, note="staircase"))
    s = site("H11 distractors_alone", 16.0, 9.0, distractors=things, start=(1.0, 4.5, 0.0))
    return HardSite("H11", "distractors_alone", "things with rails, bars, slats or steps that are not ladders, each alone", s, tuple(passes))


# H12: (distractor kind, gap to the ladder's side in m, ladder at a wall or free-standing). Gaps 0.1-0.5 m. CONFIRM
BESIDE = (("shelf", 0.1, "wall"), ("pallet_on_edge", 0.4, "wall"), ("radiator", 0.5, "wall"), ("mesh_fence", 0.3, "wall"),
          ("trestle", 0.2, "free"), ("slatted_chair", 0.3, "free"), ("railing", 0.5, "free"), ("scaffold", 0.15, "free"))


def h12() -> HardSite:
    """Each distractor 0.1-0.5 m beside a ladder: leaning ladders on the north wall, stepladders in a row."""
    w, dep = 19.0, 9.0
    ladders_, things, passes = [], [], []
    wall_x, free_x = 1.5, 1.8
    for k, (kind, gap, where) in enumerate(BESIDE):
        depth, width = D.front_size(kind)
        aid = 20 + k
        if where == "wall":                                    # north wall, ladder faces south (-90)
            lad = guenzburger(f"A{k}", aid, 10, (wall_x, dep), -90.0, 70.0, f"leaning ladder, {kind} {gap} m beside it")
            dx = lad.width_m / 2 + gap + width / 2
            thing = D.make(kind, f"{kind}_1", (wall_x + dx, dep - depth / 2 - 0.02), -90.0)
            wall_x += dx + width / 2 + 1.6
        else:                                                  # free-standing stepladder in the south row, facing south
            lad = L.Ladder(f"S{k}", aid, L.STEP, f"stepladder, {kind} {gap} m beside it", "hardset", (free_x, 3.2), -90.0, 1.9,
                           kind="step", sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
            dx = lad.width_m / 2 + gap + width / 2
            thing = D.make(kind, f"{kind}_1", (free_x + dx, 3.2), -90.0)
            free_x += dx + width / 2 + 2.0
        ladders_.append(lad)
        things.append(thing)
        mid = ((lad.footprint()[0][0] + thing.center[0]) / 2, (lad.footprint()[0][1] + thing.center[1]) / 2)
        passes.append(front_pass(lad))
        passes.append(Pass(mid, -90.0, note=f"{lad.ladder_id} and the {kind}", far=3.4, near=1.8))
    s = site("H12 distractors_beside_ladders", w, dep, ladders=ladders_, distractors=things, start=(1.0, 1.0, 0.0))
    return HardSite("H12", "distractors_beside_ladders", "a distractor 0.1-0.5 m beside a ladder: inside its box, or a record of its own", s,
                    tuple(passes))


def h13() -> HardSite:
    """Set-up faults: each ladder is NOT_OK by the facts (truth.gt_verdict), whatever the label says."""
    closed = guenzburger("F1", 30, 8, (1.8, 8.0), -90.0, 70.0, "stepladder closed and leaning on a wall")
    closed = dataclasses.replace(closed, kind="step", rung_type="step", setup_fault="closed_stepladder_leaning",
                                 outer_width_m=L.STEP_WIDTH)
    bricks = guenzburger("F2", 31, 10, (4.6, 8.0), -90.0, 70.0, "leaning ladder standing on bricks",
                         base_object="bricks", setup_fault="unsuitable_base")
    crate = L.Ladder("F3", 32, L.STEP, "stepladder standing on a crate", "hardset", (12.4, 3.0), -90.0, 1.5, kind="step",
                     base_object="crate", setup_fault="unsuitable_base", sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
    off = guenzburger("F4", 33, 10, (7.4, 8.0), -90.0, 70.0, "top 0.1 m off the wall", setup_fault="top_off_wall")
    gap = 0.10                                                     # CONFIRM (NOT_OK for any gap)
    off = dataclasses.replace(off, xy=(off.xy[0], off.xy[1] - gap), top_gap_m=gap)
    half = L.Ladder("F5", 34, L.STEP, "stepladder half open, spreader slack", "hardset", (3.0, 3.0), -90.0, 1.9, kind="step",
                    half_open=True, setup_fault="half_open_slack_spreader", sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
    # Leaning ladder with steps (Stufenanlegeleiter) at 72 deg: inside 65-75 for rungs, outside 60-70 for steps.
    stufen = guenzburger("F6", 35, 10, (10.2, 8.0), -90.0, 72.0, "Stufenanlegeleiter at 72 deg (DGUV: 60-70 for steps)",
                         rung_type="step")
    ladders_ = (closed, bricks, off, stufen, half, crate)
    s = site("H13 set_up_faults", 14.0, 8.0, ladders=ladders_, start=(1.0, 1.0, 0.0))
    return HardSite("H13", "set_up_faults", "set-up faults the label cannot show: each one NOT_OK by the facts", s,
                    tuple(front_pass(l) for l in ladders_))


# A ladder fallen onto a big bag: feet on the floor, rails resting on the bag's near top edge.
FALLEN_DEG = 25.0             # CONFIRM
BIGBAG_H = 0.95


def h14() -> HardSite:
    """Lying ladders: flat, on one rail, fallen onto a big bag. Ground truth PLEASE_CHECK (CONFIRM)."""
    length = 3.0
    flat = L.Ladder("Y1", 36, L.LEANING, "lying flat", "hardset", (5.0, 1.4), 0.0, length, lying=True, kind="leaning",
                    sticker=OK_LABEL, label_height=0.8)
    side = L.Ladder("Y2", 37, L.LEANING, "lying on its side", "hardset", (5.0, 3.6), 0.0, length, lying=True, lying_side=True,
                    kind="leaning", sticker=OK_LABEL, label_height=0.8)
    fallen = L.Ladder("Y3", 38, L.LEANING, "fallen onto a big bag", "hardset", (5.0, 5.8), 0.0, length, lying=True,
                      lying_angle_deg=FALLEN_DEG, kind="leaning", sticker=OK_LABEL, label_height=0.8)
    edge = BIGBAG_H / math.tan(math.radians(FALLEN_DEG))           # horizontal distance foot -> bag edge
    bag = L.Box("bigbag_1", "bigbag", (5.0 - edge - 0.45, 5.8), (0.9, 0.9, BIGBAG_H))
    ladders_ = (flat, side, fallen)
    s = site("H14 lying_ladders", 9.0, 7.5, ladders=ladders_, boxes=(bag,), start=(8.0, 0.8, math.pi))
    passes = tuple(p for l in ladders_ for p in (Pass(l.footprint()[0], 0.0, note=f"{l.ladder_id} from its feet"),
                                                  Pass(l.footprint()[0], 60.0 if l is flat else -60.0,       # into the room
                                                       note=f"{l.ladder_id} from the side", far=3.4)))
    return HardSite("H14", "lying_ladders", "lying ladders: flat, on one rail, fallen onto a big bag (REG02 L5 lying flat was missed)",
                    s, passes)


def lighting_site(key: str, preset: str) -> HardSite:
    """The same three ladders in front of a window, under one lighting preset (sim/scene.LIGHTING)."""
    window = L.Box("window_1", "window", (4.5, 7.0 - 0.04), (4.0, 0.06, 1.8), z0=0.5)     # in the north wall. CONFIRM
    lean = guenzburger("A1", 21, 10, (3.0, 7.0), -90.0, 70.0, "leaning ladder in front of the window")
    step = L.Ladder("S1", 22, L.STEP, "stepladder in front of the window", "hardset", (5.8, 5.2), -90.0, 1.9, kind="step",
                    sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
    stool = layher_1043("T1", 23, 3, (4.3, 4.6), -90.0, "Layher 1043 2x3 in front of the window")
    ladders_ = (lean, step, stool)
    s = site(f"{key} lighting_{preset}", 9.0, 7.0, ladders=ladders_, boxes=(window,), start=(1.0, 0.8, 0.0))
    s = dataclasses.replace(s, lighting=preset)
    return HardSite(key, f"lighting_{preset}", f"the same ladders under {preset.replace('_', ' ')}: what the light alone changes",
                    s, tuple(front_pass(l) for l in ladders_))


def walker_rows(walkers) -> list[dict]:
    """Each leg of a person's route as a floor strip of class "person" (is_ladder = false)."""
    from .people import PERSON_RADIUS
    out = []
    for w in walkers:
        for k, (a, b) in enumerate(zip(w.route, w.route[1:])):
            out.append({"name": f"{w.name}_{k}", "class": "person", "is_ladder": False,
                        "centre": [round((a[0] + b[0]) / 2, 3), round((a[1] + b[1]) / 2, 3)],
                        "size": [round(math.dist(a, b), 3), 2 * PERSON_RADIUS],
                        "yaw_deg": math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), "height_m": None})
    return out


CROSS_AHEAD_M = 1.0           # a person crosses this far in front of the ladder. CONFIRM
CROSS_HALF_M = 2.5            # ... from this far on one side to as far on the other


def h18() -> HardSite:
    """People in high-vis vests walking between the camera and the ladders while the camera
    walks up: occlusion (one track split in two?) and a person as a record."""
    from .people import OUTFITS, Walker
    lean = guenzburger("A1", 24, 10, (2.5, 8.0), -90.0, 70.0, "leaning ladder, a person crosses in front")
    step = L.Ladder("S1", 25, L.STEP, "stepladder, a person crosses in front", "hardset", (6.5, 5.0), -90.0, 1.9, kind="step",
                    sticker=OK_LABEL, label_height=L.DEFAULT_LABEL_HEIGHT)
    stool = layher_1043("T1", 26, 3, (10.5, 5.0), -90.0, "Layher 1043 2x3, a person crosses in front")
    ladders_ = (lean, step, stool)
    walkers = []
    for k, lad in enumerate(ladders_):
        (cx, cy), a = lad.footprint()[0], math.radians(lad.aisle_yaw_deg)
        fx, fy = cx + (CROSS_AHEAD_M + 0.4) * math.cos(a), cy + (CROSS_AHEAD_M + 0.4) * math.sin(a)
        side = (-math.sin(a), math.cos(a))
        route = ((fx - CROSS_HALF_M * side[0], fy - CROSS_HALF_M * side[1]), (fx + CROSS_HALF_M * side[0], fy + CROSS_HALF_M * side[1]))
        vest, helmet = OUTFITS[k % len(OUTFITS)]
        walkers.append(Walker(f"worker_{k}", route, speed=1.15, dwell_s=1.0, start_m=0.6 * k, vest_rgba=vest, helmet_rgba=helmet))
    s = site("H18 people_crossing", 13.0, 8.0, ladders=ladders_, start=(1.0, 0.8, 0.0))
    return HardSite("H18", "people_crossing", "people walking between the camera and the ladder: occlusion, a person as a record",
                    s, tuple(front_pass(l) for l in ladders_), walkers=tuple(walkers))


def regression(name: str) -> HardSite:
    from . import generate
    base = generate.get_site(REG_SITES[name])
    passes = [front_pass(l) for l in base.ladders] + [front_pass(d) for d in base.distractors]
    return HardSite(name, f"copy of {REG_SITES[name]}", "regression: today's standard site", base, tuple(passes))


BUILDERS = {"H04": h04, "H05": h05, "H06": h06, "H07": h07, "H08": h08, "H09": h09, "H10": h10, "H11": h11, "H12": h12, "H13": h13, "H14": h14, "H15": lambda: lighting_site("H15", "normal"),
            "H16": lambda: lighting_site("H16", "backlight"), "H17": lambda: lighting_site("H17", "low_light"), "H18": h18,
            **{k: (lambda k=k: regression(k)) for k in REG_SITES}}
NAMES = tuple(BUILDERS)


def get(name: str) -> HardSite:
    key = name.split()[0].upper()
    if key not in BUILDERS:
        raise ValueError(f"unknown hard-set site {name!r}; use one of {', '.join(NAMES)}")
    return BUILDERS[key]()


# ------------------------------------------------------------------ running one site

def _light(obs) -> SimpleNamespace:
    """What the item stand-in needs of a frame, without the images (memory)."""
    t = obs.truth
    return SimpleNamespace(name=obs.name, truth={"segmentation": t["segmentation"].astype(np.int16), "ladder_of_geom": t["ladder_of_geom"],
                                                 "colour_T_world": t["colour_T_world"], "site": t["site"]})


def label_reading_pose(lad: L.Ladder, camera_height_m: float, read_m: float = 0.40, fov_margin_deg: float = 27.0):
    """Camera pose in front of the label, as ssp/mission.py would choose it: `read_m` away, or
    further if the label is so far above or below the level camera that it would be out of view."""
    from . import ladders as LG
    if lad.sticker.missing:
        return None
    pos, _ = LG.sticker_pose(lad, LG.label_height(lad), lad.label_side, back=lad.sticker.facing_wall)
    a = math.radians(lad.aisle_yaw_deg)
    c, s = math.cos(a), math.sin(a)
    wx = lad.xy[0] + c * pos[0] - s * pos[1]
    wy = lad.xy[1] + s * pos[0] + c * pos[1]
    height = pos[2] + lad.base_height_m
    d = max(read_m, abs(height - camera_height_m) / math.tan(math.radians(fov_margin_deg)))
    return (wx + d * c, wy + d * s, a + math.pi), (wx, wy)


def run_site(name: str, out_dir: Path, detector, detector_name: str, seed: int = 0) -> dict:
    """Run one hard-set site; writes <out_dir>/bag/<name>/ and <out_dir>/inspect/<name>/."""
    from ssp.patrol import Patrol, decide_and_write

    from . import standins, truth
    from .adapters import SimSource
    from .robot import ROBOT_RADIUS, SimRobot
    hs = get(name)
    bag_dir, insp_dir = Path(out_dir) / "bag" / hs.name, Path(out_dir) / "inspect" / hs.name
    for d in (bag_dir, insp_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    robot = SimRobot(site=hs.site, seed=seed, build_dir=Path(out_dir) / "build" / hs.name, people=list(hs.walkers))
    source = SimSource(robot)
    patrol = Patrol(detector, bag_dir)
    light, poses, skipped = {}, [], 0
    for p in hs.passes:
        for cx, cy, yaw in p.camera_poses():
            bx, by = cx - robot.camera_offset * math.cos(yaw), cy - robot.camera_offset * math.sin(yaw)
            if robot.collides(bx, by):
                skipped += 1
                continue
            if len(robot.crowd):                                       # people walk on between two frames
                robot.crowd.step(FRAME_DT_S, (bx, by), ROBOT_RADIUS)
                robot._write_people(robot.data)
            robot.set_pose(bx, by, yaw)
            robot.time += FRAME_DT_S
            obs = source.grab()
            if patrol.observe(obs):
                light[obs.name] = _light(obs)
            poses.append({"frame": obs.name, "pass": p.note, "x": round(bx, 3), "y": round(by, 3), "yaw": round(yaw, 4)})
    rows = truth.truth_rows(hs.site)
    objects = truth.object_rows(hs.site) + walker_rows(hs.walkers)

    def write(folder: Path, mode: str, extra: dict) -> None:
        records, result = decide_and_write(patrol, hs.site.date, f"hardset {hs.name}", pdf=False)
        (folder / "ground_truth.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
        (folder / "objects.json").write_text(json.dumps(objects, indent=1), encoding="utf-8")
        (folder / "poses.json").write_text(json.dumps(poses, indent=1), encoding="utf-8")
        tracks = [{"track_id": t.track_id, "sightings": len(t.sightings), "best_conf": round(max(s.conf for s in t.sightings), 3),
                   "position": [round(v, 3) for v in t.position] if any(s.position for s in t.sightings) else None}
                  for t in patrol.tracker.tracks]
        (folder / "tracks.json").write_text(json.dumps(tracks, indent=1), encoding="utf-8")
        (folder / "run.json").write_text(json.dumps({
            "source": "sim hard set", "site": hs.name, "site_name": hs.site.name, "title": hs.title, "why": hs.why, "mode": mode,
            "detector": detector_name, "pose": "simulator truth (camera put at fixed poses; no navigation)",
            "frames": len(poses), "poses_skipped_in_collision": skipped, "boxes": patrol.boxes_seen,
            "records": len(records), "errors": result["errors"], "today": hs.site.date.isoformat(), **extra}, indent=1), encoding="utf-8")

    write(bag_dir, "bag", {"label_reader": "none (as on a recorded bag)", "item_inspector": "none"})

    # inspect: the same tracks, plus label close-ups and the item stand-in.
    shutil.copytree(bag_dir / "photos", insp_dir / "photos", dirs_exist_ok=True)
    patrol.out, patrol.photo_dir = insp_dir, insp_dir / "photos"
    reader, inspector = standins.MockLabelReader(seed), standins.MockInspector(seed)
    tracks = patrol.tracks()
    cam_h = robot.sensors.camera_height_m
    reads = 0
    for lad in hs.site.ladders:
        pose = label_reading_pose(lad, cam_h)
        if pose is None or not tracks:
            continue
        (cx, cy, yaw), label_xy = pose
        track = min(tracks, key=lambda t: math.dist(t.position, label_xy))
        if math.dist(track.position, label_xy) > 1.5:              # no track there: the patrol does not know this ladder
            continue
        bx, by = cx - robot.camera_offset * math.cos(yaw), cy - robot.camera_offset * math.sin(yaw)
        for k in range(2):                                         # two looks, as ssp/mission.py
            robot.set_pose(bx, by, yaw)
            robot.time += FRAME_DT_S
            close = source.grab()
            reading = reader.read(close)
            if reading is not None:
                patrol.add_label(track, reading, patrol.save_photo(close, "_label"))
                reads += 1
    for t in tracks:
        views = [(light[s.frame], s.box, f"{s.frame}.jpg") for s in t.sightings if s.frame in light]
        if views:
            items, appearance = inspector.inspect(views)
            patrol.add_items(t, items, appearance)
    write(insp_dir, "inspect", {"label_reader": "MOCK: ground truth with injected errors (sim/standins.py)",
                                "label_close_ups": "placed from the ground truth (the teleoperator's stand-in)",
                                "label_reads": reads, "item_inspector": "MOCK: ground truth with injected errors (sim/standins.py)"})
    robot.close()
    return {"site": hs.name, "frames": len(poses), "skipped": skipped, "records": len(patrol.tracks())}


# ------------------------------------------------------------------ training sites (tools/render_dataset.py)

def training_site(seed: int) -> L.Site:
    """A random room for training images, with what the detector misses or confuses: Tritte,
    two-sided stepladders (to be seen from the side), platform ladders, leaning ladders with rungs
    or steps, and every distractor kind. Never one of the evaluation seeds."""
    assert seed not in EVAL_SEEDS, f"seed {seed} is an evaluation seed: never train on it"
    rng = np.random.default_rng(10_000 + seed)
    w, d = 13.0, 9.0
    ladders_, things = [], []
    spots = [(x, y) for x in (2.2, 4.8, 7.4, 10.0) for y in (2.4, 5.4)]
    order = list(rng.permutation(len(spots)))
    n_ladders = 5
    for k in range(n_ladders):                                    # free-standing: stools and stepladders
        xy = spots[order.pop()]
        yaw = float(rng.uniform(-180, 180))
        pick = int(rng.integers(5))
        aid = k + 1
        if pick == 0:
            lad = step_stool(f"L{aid}", aid, xy, yaw, "Tritt", steps=int(rng.integers(2, 4)), height_m=float(rng.uniform(0.4, 0.7)))
        elif pick == 1:
            lad = layher_1043(f"L{aid}", aid, int(rng.integers(3, 5)), xy, yaw, "Layher 1043 Tritt")
        elif pick == 2:
            lad = layher_1043(f"L{aid}", aid, int(rng.integers(5, 9)), xy, yaw, "Layher 1043 two-sided")
        elif pick == 3:
            lad = layher_1064(f"L{aid}", aid, int(rng.choice([3, 5, 7])), xy, yaw, "Layher 1064 platform")
        else:
            lad = L.Ladder(f"L{aid}", aid, L.STEP, "stepladder", "train", xy, yaw, float(rng.uniform(1.4, 2.1)), kind="step",
                           two_sided=bool(rng.random() < 0.5), sticker=OK_LABEL, label_height=0.6)
        ladders_.append(lad)
    for k, (wall_x, rung_type) in enumerate(((float(rng.uniform(1.5, 5.5)), "rung"), (float(rng.uniform(7.5, 11.5)), str(rng.choice(["rung", "step"]))))):
        aid = n_ladders + k + 1
        ladders_.append(guenzburger(f"L{aid}", aid, int(rng.integers(8, 12)), (wall_x, d), -90.0, float(rng.uniform(62, 76)),
                                    "leaning", rung_type=rung_type))
    wall_kinds = ["mesh_fence", "radiator"]                       # long or wall-mounted: against the south wall
    kinds = list(rng.permutation([k for k in D.KINDS if k not in wall_kinds + ["staircase"]]))
    for k, xy in enumerate(spots[i] for i in order):              # the spots left: compact distractors in the open
        if not kinds:
            break
        things.append(D.make(str(kinds.pop()), f"distractor_{k}", xy, float(rng.uniform(-180, 180))))
    wall_kinds.append(str(kinds.pop()) if kinds else "shelf")
    for k, kind in enumerate(wall_kinds):
        depth, _ = D.front_size(kind)
        things.append(D.make(kind, f"wall_distractor_{k}", (2.5 + 4.2 * k, depth / 2 + 0.03), 90.0))
    if rng.random() < 0.7:
        things.append(D.staircase("staircase_0", (w - 2.8, float(rng.choice([3.9, 7.2]))), 180.0))   # between the rows of spots
    return site(f"Training room, seed {seed}", w, d, ladders=ladders_, distractors=things, start=(0.8, 0.8, 0.0))
