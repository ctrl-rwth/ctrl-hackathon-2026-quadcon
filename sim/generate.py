"""Seeded site generator: the same building, different ladders in different places and states.

    get_site("default")   the hand-made site (8 ladders, one per state of the brief)
    get_site("s3")        generated site with seed 3 (12 ladders)
    get_site("seed:17")   any seed

Across the presets s1..s5 every type, material, label state and anomaly below appears at least
once (tests/test_sim_generate.py checks it). Everything about the ladders is invented:
manufacturers, type numbers, inventory numbers and the label design are ours.

Not generated (listed in NIGHT_REPORT.md): cracked rail, bent rung, worn feet, uneven ground,
top not resting on the wall, round rails, rope-operated ladders.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

import numpy as np

from . import layout as L
from . import nav
from .fixtures import Fixture

MANUFACTURERS = ("Alpenstieg", "Nordholm", "Kraxelwerk", "Sprossfix", "Hochwerk")      # invented
N_LADDERS = 12

# Wall places for leaning ladders: (point on the wall face, direction the ladder faces, room).
WALL_SLOTS = (
    ((0.0, 2.4), 0, "hall"), ((0.0, 4.3), 0, "hall"), ((0.0, 7.6), 0, "hall"),
    ((2.2, 10.0), -90, "hall"), ((4.2, 10.0), -90, "hall"), ((8.3, 10.0), -90, "hall"),
    ((5.0, 0.0), 90, "hall"), ((7.3, 0.0), 90, "hall"),
    ((10.0, 2.2), 180, "hall"), ((10.0, 7.6), 180, "hall"),
    ((16.4, 1.6), 180, "room_a"), ((14.4, 0.0), 90, "room_a"),
    ((16.4, 7.4), 180, "room_b"), ((14.4, 10.0), -90, "room_b"),
)
# Free places for standing ladders: (centre, direction it faces, room).
FREE_SLOTS = (
    ((2.3, 5.9), 0, "hall"), ((5.0, 2.3), 90, "hall"), ((8.4, 3.2), 180, "hall"), ((5.0, 7.3), -90, "hall"),
    ((8.3, 7.9), 200, "hall"), ((1.6, 8.6), -30, "hall"), ((14.6, 2.6), 180, "room_a"), ((14.6, 7.6), 180, "room_b"),
    ((11.2, 1.6), 90, "corridor"), ((11.2, 8.2), -90, "corridor"),
)
# What is special about a ladder. Each entry: (name, changes to the Ladder, label state).
LEANING_STATES = (
    ("ok: inspected, valid", {}, "valid"),
    ("inspection overdue", {}, "overdue"),
    ("leaning too steep", {"angle_deg": 82.0}, "valid"),
    ("leaning too flat", {"angle_deg": 57.0}, "valid"),
    ("standing on a pallet", {"on_pallet": True}, "valid"),
    ("label faces the wall", {}, "facing_wall"),
    ("rail bent", {"anomalies": ("bent_rail",)}, "valid"),
    ("rung missing", {"anomalies": ("missing_rung",)}, "valid"),
    ("inspection label missing", {}, "missing"),
    ("lying on the floor", {"lying": True}, "valid"),
    ("label torn", {}, "torn"),
    ("ok: inspection due this month", {}, "due"),
    ("foot cap missing", {"anomalies": ("missing_foot_cap",)}, "valid"),
    ("partly hidden behind a big bag", {"hidden": True}, "valid"),
    ("pictogram strip missing", {"anomalies": ("no_pictograms",)}, "valid"),
)
STANDING_STATES = (
    ("ok: inspected, valid", {}, "valid"),
    ("inspection grid empty", {}, "empty"),
    ("label dirty", {}, "dirty"),
    ("spreader loose", {"anomalies": ("spreader_loose",)}, "valid"),
    ("spreader missing", {"anomalies": ("spreader_missing",)}, "valid"),
    ("rust on the fittings", {"anomalies": ("rust",)}, "valid"),
    ("step missing", {"anomalies": ("missing_rung",)}, "valid"),
    ("standing on a pallet", {"on_pallet": True}, "valid"),
    ("inspection overdue", {}, "overdue"),
    ("ok: inspection due this month", {}, "due"),
)
# Standing types in rotation: (kind, two-sided, hinge height range).
STANDING_KINDS = (("step", False, (1.5, 2.1)), ("step", True, (1.5, 2.1)), ("multipurpose", True, (1.6, 2.0)),
                  ("platform", False, (1.2, 1.6)), ("stool", False, (0.5, 0.75)))
SPREADER_KINDS = ("step", "multipurpose", "platform")


def _sticker(state: str, site_date: dt.date, rng: np.random.Generator) -> L.StickerTruth:
    months = site_date.year * 12 + site_date.month - 1
    if state == "valid":
        m = months + int(rng.integers(1, 12))
    elif state == "due":
        m = months
    elif state == "overdue":
        m = months - int(rng.integers(1, 14))
    else:
        m = months + 6
    date = dict(next_month=m % 12 + 1, next_year=m // 12)
    if state == "empty":
        return L.StickerTruth(grid_empty=True)
    if state == "missing":
        return L.StickerTruth(missing=True)
    return L.StickerTruth(**date, dirty=state == "dirty", torn=state == "torn", facing_wall=state == "facing_wall")


def _clear(centre, others, margin: float) -> bool:
    return all(math.hypot(centre[0] - c[0], centre[1] - c[1]) >= margin for c in others)


def generate_site(seed: int, n_ladders: int = N_LADDERS) -> L.Site:
    rng = np.random.default_rng(seed)
    base = L.default_site()
    walls = [b for b in base.boxes if b.kind in ("wall", "column", "partition")]
    site_date = base.date
    n_lean = n_ladders // 2 + int(rng.integers(0, 2))
    n_stand = n_ladders - n_lean

    def slot_centre(slot, leaning: bool) -> tuple[float, float]:
        (x, y), yaw, _ = slot
        if not leaning:
            return x, y
        a = math.radians(yaw)                               # a leaning ladder's feet stand about 1 m off the wall
        return x + 0.6 * math.cos(a), y + 0.6 * math.sin(a)

    for _ in range(500):                                    # places far enough apart that the robot can pass between
        wall_idx = list(rng.permutation(len(WALL_SLOTS))[:n_lean])
        free_idx = list(rng.permutation(len(FREE_SLOTS))[:n_stand])
        centres = [slot_centre(WALL_SLOTS[i], True) for i in wall_idx] + [slot_centre(FREE_SLOTS[i], False) for i in free_idx]
        if all(_clear(c, centres[:i], 1.9) for i, c in enumerate(centres)):
            break
    else:
        raise RuntimeError(f"no ladder placement found for seed {seed}")
    # Rotate through the decks so that neighbouring seeds get different states.
    lean_states = [LEANING_STATES[(seed * 5 + i) % len(LEANING_STATES)] for i in range(n_lean)]
    stand_states = [STANDING_STATES[(seed * 3 + i) % len(STANDING_STATES)] for i in range(n_stand)]

    ladders: list[L.Ladder] = []
    extra_boxes: list[L.Box] = []

    def common(k: int, state: str) -> dict:
        maker = MANUFACTURERS[int(rng.integers(len(MANUFACTURERS)))]
        return dict(ladder_id=f"L{k}", aruco_id=k, state=state, material=L.MATERIALS[(seed + k) % len(L.MATERIALS)],
                    label_side=int(rng.choice([-1, 1])), label_variant=str(rng.choice(["round", "grid", "both"])),
                    inventory_number=f"INV-{int(rng.integers(1000, 9999))}", manufacturer=maker,
                    article_number=f"{maker[:2].upper()}-{int(rng.integers(100, 999))}", handwritten=bool(rng.random() < 0.3))

    k = 0
    for slot, (state, changes, label_state) in zip(wall_idx, lean_states):
        k += 1
        wall_point, yaw, room = WALL_SLOTS[slot]
        kind = L.LEANING_KINDS[(seed + k) % len(L.LEANING_KINDS)]
        length = float(np.round(rng.uniform(2.4, 4.0 if kind == "extension" else 3.4), 1))
        if room != "hall":
            length = min(length, 3.0)                         # the small rooms are 4 m deep
        kw = dict(common(k, state), kind=kind, sticker=_sticker(label_state, site_date, rng))
        kw.update(changes)
        angle = kw.pop("angle_deg", float(np.round(rng.uniform(67.5, 72.5), 1)))
        kw["label_height"] = float(np.round(rng.uniform(0.3, 1.2), 2))
        if kw.get("lying"):
            a = math.radians(yaw)                             # lies along the wall, 0.5 m off it
            along = (-math.sin(a), math.cos(a))
            xy = (wall_point[0] + 0.5 * math.cos(a) + along[0] * length / 2, wall_point[1] + 0.5 * math.sin(a) + along[1] * length / 2)
            lad = L.Ladder(ladder_type=L.LEANING, room=room, xy=xy, aisle_yaw_deg=yaw + 90, length_m=length, angle_deg=angle, **kw)
        else:
            lad = _leaning(kw, wall_point, yaw, angle, length, room)
        ladders.append(lad)
        if lad.hidden:                                        # a big bag in front of it, off to one side
            a = math.radians(yaw)
            dx, dy = math.cos(a), math.sin(a)
            bx = lad.xy[0] + 0.75 * dx - 0.55 * dy
            by = lad.xy[1] + 0.75 * dy + 0.55 * dx
            extra_boxes.append(L.Box(f"bigbag_hide_{k}", "bigbag", (bx, by), (0.9, 0.9, 1.0), yaw_deg=yaw))

    for slot, (state, changes, label_state) in zip(free_idx, stand_states):
        k += 1
        centre, yaw, room = FREE_SLOTS[slot]
        kind, two_sided, (h0, h1) = STANDING_KINDS[(seed + k) % len(STANDING_KINDS)]
        needs_spreader = any(a.startswith("spreader") for a in changes.get("anomalies", ()))
        if needs_spreader and kind not in SPREADER_KINDS:
            kind, two_sided, (h0, h1) = STANDING_KINDS[0]
        height = float(np.round(rng.uniform(h0, h1), 2))
        kw = dict(common(k, state), kind=kind, two_sided=two_sided, sticker=_sticker(label_state, site_date, rng))
        kw.update(changes)
        top = height * 0.8
        kw["label_height"] = float(np.round(rng.uniform(min(0.3, top), min(1.2, top)), 2))
        ladders.append(L.Ladder(ladder_type=L.STEP, room=room, xy=centre, aisle_yaw_deg=float(yaw), length_m=height, **kw))

    # Obstacles and distractors, kept away from the ladders, the doors and the start.
    taken = [lad.footprint()[0] for lad in ladders] + [(2.2, 1.6), (10.1, 5.0), (12.3, 2.5), (12.3, 7.5)]
    taken += [b.center for b in extra_boxes]
    spots = [(1.0, 0.9), (8.9, 0.9), (5.0, 9.2), (9.1, 5.3), (0.9, 9.2), (3.2, 5.0), (7.2, 5.0), (15.6, 4.2), (15.6, 5.8),
             (13.0, 9.2), (3.4, 0.7), (6.3, 9.3), (0.8, 5.4), (9.2, 9.2), (13.0, 0.8), (10.8, 9.3), (10.8, 0.7), (6.8, 1.0)]
    order = rng.permutation(len(spots))
    kinds = ["bigbag", "bigbag", "pallet", "timber"]
    for i in order:
        if not kinds:
            break
        if _clear(spots[i], taken, 1.5):
            kind = kinds.pop()
            size = {"bigbag": (0.9, 0.9, float(rng.uniform(0.85, 1.0))), "pallet": (1.2, 0.8, 3 * L.PALLET_H),
                    "timber": (1.6, 0.6, 0.4)}[kind]
            extra_boxes.append(L.Box(f"{kind}_{i}", kind, spots[i], size, yaw_deg=float(rng.uniform(-15, 15))))
            taken.append(spots[i])
    distractors = []
    for name, kind, size in (("shelf", "shelf", (1.0, 0.4, 1.8)), ("scaffold", "scaffold", (1.2, 0.1, 2.0)),
                             ("railing", "railing", (1.5, 0.06, 1.0))):
        for i in rng.permutation(len(spots)):
            if _clear(spots[i], taken, 1.25):
                distractors.append(L.Box(name, kind, spots[i], size, yaw_deg=float(rng.choice([0, 90]))))
                taken.append(spots[i])
                break
    site = L.Site(name=f"Mock site, seed {seed}", date=site_date, bounds=base.bounds, boxes=tuple(walls + extra_boxes),
                  ladders=tuple(ladders), start_pose=base.start_pose, distractors=tuple(distractors),
                  fixtures=site_fixtures(seed, taken))
    return _keep_reachable(site)


PLAN_INFLATE_M = 0.5        # the same clearance the patrol plans with (sim/mission.py)
KEY_POINTS = ((5.0, 2.5), (5.0, 7.5), (11.2, 5.0), (14.4, 2.5), (14.4, 7.5))      # hall south and north, corridor, both rooms


def unreachable(site: L.Site) -> list[str]:
    """What the robot cannot get to from the start: rooms, or the space in front of a ladder."""
    grid = nav.Grid(site, PLAN_INFLATE_M)
    nx, ny = grid.shape
    seen = np.zeros(grid.shape, bool)
    stack = [grid.cell(*site.start_pose[:2])]
    while stack:                                             # flood fill over the free cells
        i, j = stack.pop()
        if not (0 <= i < nx and 0 <= j < ny) or seen[i, j] or grid.blocked[i, j]:
            continue
        seen[i, j] = True
        stack += [(i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)]

    def near(x: float, y: float, r: int = 3) -> bool:
        i, j = grid.cell(x, y)
        return bool(seen[max(0, i - r):i + r + 1, max(0, j - r):j + r + 1].any())

    # A key point may itself be taken by a ladder: any reachable cell within 1.2 m of it will do.
    missing = [f"area at {p}" for p in KEY_POINTS if not near(*p, r=12)]
    for lad in site.ladders:
        cx, cy = lad.footprint()[0]
        angles = range(0, 360, 45) if lad.lying else (-30, 0, 30)
        ok = any(near(cx + d * math.cos(math.radians(lad.aisle_yaw_deg + a)), cy + d * math.sin(math.radians(lad.aisle_yaw_deg + a)), 2)
                 for a in angles for d in (1.8, 2.2, 2.6))
        if not ok and not lad.hidden:                        # a hidden ladder may be hard to reach: that is its point
            missing.append(f"front of {lad.ladder_id}")
    return missing


def _keep_reachable(site: L.Site) -> L.Site:
    """Take away, one at a time, what was put down last (floor fixtures, things blocking a
    fixture, distractors, loose obstacles) until every room and every ladder can be reached.
    Walls, columns, ladders and the bag that hides a ladder stay."""
    for _ in range(40):
        if not unreachable(site):
            return site
        floor = [f for f in site.fixtures if f.kind in ("waste_pile", "gas_bottle")]
        blocked = [f for f in site.fixtures if f.blocked]
        loose = [b for b in site.boxes if b.kind in ("bigbag", "pallet", "timber") and not b.name.startswith("bigbag_hide")]
        if floor:
            site = dataclasses.replace(site, fixtures=tuple(f for f in site.fixtures if f is not floor[-1]))
        elif blocked:
            site = dataclasses.replace(site, fixtures=tuple(dataclasses.replace(f, blocked=False) if f is blocked[-1] else f
                                                            for f in site.fixtures))
        elif site.distractors:
            site = dataclasses.replace(site, distractors=site.distractors[:-1])
        elif loose:
            site = dataclasses.replace(site, boxes=tuple(b for b in site.boxes if b is not loose[-1]))
        else:
            break
    return site


# Wall places for fire-safety fixtures: (point on the wall face, direction it faces).
FIXTURE_WALLS = (((0.0, 5.6), 0), ((10.0, 6.4), 180), ((10.0, 3.6), 180), ((6.3, 10.0), -90), ((3.0, 0.0), 90),
                 ((12.2, 5.0), 180), ((12.4, 4.2), 0), ((12.4, 5.9), 0), ((10.2, 0.9), 0), ((10.2, 9.1), 0))
FIXTURE_FLOOR = ((3.2, 5.0), (7.2, 5.0), (13.0, 9.2), (15.7, 4.2), (13.0, 0.8), (0.8, 5.4), (11.2, 5.0))


def site_fixtures(seed: int, taken: list | None = None) -> tuple:
    """Extinguishers, exit signs, a first-aid kit, sometimes a waste pile and a gas bottle,
    with the faults varied by seed so that every outcome occurs across the presets."""
    rng = np.random.default_rng(seed + 500)
    taken = list(taken or [])
    walls = [w for w in FIXTURE_WALLS if _clear((w[0][0] + 0.6 * math.cos(math.radians(w[1])), w[0][1] + 0.6 * math.sin(math.radians(w[1]))), taken, 1.3)]
    order = list(rng.permutation(len(walls)))
    take_wall = lambda: walls[order.pop()] if order else None
    out = []

    def wall(name: str, kind: str, **kw) -> None:
        w = take_wall()
        if w is not None:
            out.append(Fixture(name, kind, w[0], float(w[1]), **kw))
            taken.append((w[0][0] + 0.6 * math.cos(math.radians(w[1])), w[0][1] + 0.6 * math.sin(math.radians(w[1]))))

    wall("fx_extinguisher_1", "extinguisher", blocked=seed % 3 == 1, overdue=seed % 4 == 2)
    wall("fx_extinguisher_2", "extinguisher")
    wall("fx_exit_sign_1", "exit_sign")
    wall("fx_exit_door_1", "exit_door", blocked=seed % 2 == 1)
    if seed % 5 != 3:
        wall("fx_first_aid_1", "first_aid")
    floor = [p for p in FIXTURE_FLOOR if _clear(p, taken, 1.6)]
    rng.shuffle(floor)
    if seed % 2 == 0 and floor:
        out.append(Fixture("fx_waste_pile_1", "waste_pile", floor.pop()))
        taken.append(out[-1].xy)
    floor = [p for p in floor if _clear(p, taken, 1.6)]
    if seed % 3 != 0 and floor:
        out.append(Fixture("fx_gas_bottle_1", "gas_bottle", floor.pop()))
    return tuple(out)


def _leaning(kw: dict, wall_point, yaw, angle, length, room) -> L.Ladder:
    a = math.radians(yaw)
    run = length * math.cos(math.radians(angle)) + L.RAIL_D        # feet stand this far off the wall
    xy = (wall_point[0] + run * math.cos(a), wall_point[1] + run * math.sin(a))
    return L.Ladder(ladder_type=L.LEANING, room=room, xy=xy, aisle_yaw_deg=float(yaw), length_m=length, angle_deg=angle, **kw)


PRESET_SEEDS = {"s1": 1, "s2": 2, "s3": 3, "s4": 4, "s5": 5}


def get_site(name: str) -> L.Site:
    if name == "default":
        site = L.default_site()
        busy = [l.footprint()[0] for l in site.ladders] + [b.center for b in site.boxes if b.kind not in ("wall",)] + [site.start_pose[:2]]
        return dataclasses.replace(site, fixtures=site_fixtures(0, busy))
    if name in PRESET_SEEDS:
        return generate_site(PRESET_SEEDS[name])
    if name.startswith("seed:"):
        return generate_site(int(name.split(":", 1)[1]))
    if name == "construction":
        from .construction import construction_site
        return construction_site()
    from . import hardset                                   # here, not at the top: hardset imports this module
    if name.split()[0].upper() in hardset.NAMES:
        return hardset.get(name).site                       # its people (H18) come with --disturb people only
    raise ValueError(f"unknown site {name!r}; use 'default', one of {sorted(PRESET_SEEDS)}, 'seed:<n>' or a hard-set site {hardset.NAMES}")
