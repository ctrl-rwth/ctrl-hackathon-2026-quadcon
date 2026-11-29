"""One construction site that looks like one: a 16 x 12 m concrete shell with a side room,
window openings, columns and a stair, every kind of ladder and ladder state of the other sites,
and everything that has been mistaken for a ladder, among the clutter of a real site.

    generate.get_site("construction")
    python tools/sim_teleop.py --site construction          (the two workers walk)
    python tools/scan_bench.py out/scan_bench/site --sites construction

Ladders (ground truth in sim/truth.py, as for every site):
    north wall   C1 ok, C2 overdue, C3 too steep (82 deg), C4 too flat (56 deg)
    south wall   C5 closed stepladder used as a leaning ladder, C6 on a pallet, C7 on bricks,
                 C8 Stufenanlegeleiter at 72 deg
    west wall    C18 top 0.1 m off the wall
    free         C9 inspection grid empty, C10 label dirty, C11 spreader loose, C12 Layher 1043 2x6,
                 C13 Layher 1043 2x3 (Tritt), C14 2-step stool beside the exit door,
                 C15 lying on the floor
    side room    C16 Layher 1064 platform ladder, C17 half open with a slack spreader
Not ladders: stair, scaffold frame, shelf, fence panel, trestle, pallet on edge, radiator, slatted
chair, big bags, brick stack, cement bags, IBC container, cable drum, wheelbarrow, toolbox, cones,
barrier, formwork panels, columns, exit door, first-aid box, extinguisher, exit sign.

Every size is our guess (CONFIRM) unless sim/hardset.py cites a source for it. The look comes
from generated textures (sim/textures.construction_images) on primitives: no 3D model, no photo.
Simulation results are not evidence for the real robot.
"""
from __future__ import annotations

import dataclasses
import math

from . import distractors as D
from . import hardset as H
from . import layout as L
from .fixtures import Fixture

W, DEPTH = 16.0, 12.0                    # hall, inner size
ROOM_X, ROOM_Y = 11.5, 7.0               # side room: x 11.5..16, y 7..12
DOOR = (8.6, 10.2)                       # door in the side room's west wall (y range), 1.6 m


def _date_label(month: int, year: int) -> L.StickerTruth:
    return L.StickerTruth(next_month=month, next_year=year)


def ladders() -> list[L.Ladder]:
    ok = H.OK_LABEL
    out = [
        # North wall, facing south (-90).
        H.guenzburger("C1", 1, 10, (1.6, DEPTH), -90.0, 70.0, "ok: inspected this month", sticker=ok),
        H.guenzburger("C2", 2, 10, (5.6, DEPTH), -90.0, 68.0, "inspection overdue", sticker=_date_label(8, 2026)),
        H.guenzburger("C3", 3, 10, (7.4, DEPTH), -90.0, 82.0, "leaning too steep", sticker=_date_label(3, 2027)),
        H.guenzburger("C4", 4, 10, (9.8, DEPTH), -90.0, 56.0, "leaning too flat", sticker=_date_label(6, 2027)),
        # South wall, facing north (90).
        dataclasses.replace(H.guenzburger("C5", 5, 8, (1.8, 0.0), 90.0, 70.0, "stepladder closed and leaning on a wall"),
                            kind="step", rung_type="step", setup_fault="closed_stepladder_leaning", outer_width_m=L.STEP_WIDTH),
        H.guenzburger("C6", 6, 10, (5.4, 0.0), 90.0, 70.0, "standing on a pallet", on_pallet=True, sticker=_date_label(4, 2027)),
        H.guenzburger("C7", 7, 10, (8.0, 0.0), 90.0, 70.0, "standing on bricks", base_object="bricks", setup_fault="unsuitable_base"),
        H.guenzburger("C8", 8, 10, (10.4, 0.0), 90.0, 72.0, "Stufenanlegeleiter at 72 deg", rung_type="step"),
        # West wall, facing east: the top 0.1 m off the wall (resting on nothing). CONFIRM gap
        dataclasses.replace(H.guenzburger("C18", 18, 10, (0.0, 1.7), 0.0, 70.0, "top 0.1 m off the wall", setup_fault="top_off_wall"),
                            top_gap_m=0.10, xy=(H.guenzburger("x", 0, 10, (0.0, 1.7), 0.0, 70.0, "").xy[0] + 0.10, 1.7)),
        # Free-standing in the hall.
        L.Ladder("C9", 9, L.STEP, "inspection grid empty", "hall", (2.8, 9.2), -90.0, 1.9, kind="step",
                 sticker=L.StickerTruth(grid_empty=True), label_height=L.DEFAULT_LABEL_HEIGHT),
        L.Ladder("C10", 10, L.STEP, "label dirty", "hall", (6.6, 6.0), 180.0, 1.9, kind="step",
                 sticker=L.StickerTruth(next_month=2, next_year=2027, dirty=True), label_height=L.DEFAULT_LABEL_HEIGHT),
        L.Ladder("C11", 11, L.STEP, "spreader loose", "hall", (10.0, 5.4), 0.0, 1.9, kind="step", spreader_loose=True,
                 sticker=_date_label(9, 2027), label_height=L.DEFAULT_LABEL_HEIGHT),
        H.layher_1043("C12", 12, 6, (13.6, 4.2), 180.0, "Layher 1043 2x6 two-sided", room="hall"),
        H.layher_1043("C13", 13, 3, (6.6, 2.6), 90.0, "Layher 1043 2x3 (Tritt)", room="hall"),
        H.step_stool("C14", 14, (0.32, 7.05), 0.0, "Tritt, 2 steps, beside the exit door", room="hall"),
        L.Ladder("C15", 15, L.LEANING, "lying on the floor", "hall", (15.3, 6.5), 90.0, 3.0, lying=True, kind="leaning",
                 sticker=ok, label_height=0.8),
        # Side room.
        H.layher_1064("C16", 16, 5, (14.6, 10.6), 180.0, "Layher 1064 platform ladder", room="side_room"),
        L.Ladder("C17", 17, L.STEP, "stepladder half open, spreader slack", "side_room", (14.8, 8.1), 180.0, 1.9, kind="step",
                 half_open=True, setup_fault="half_open_slack_spreader", sticker=ok, label_height=L.DEFAULT_LABEL_HEIGHT),
    ]
    return out


def boxes() -> list[L.Box]:
    t = 0.15
    return [
        # The side room: walls with a door towards the hall.
        L._wall("side_room_w_s", ROOM_X, ROOM_Y, ROOM_X, DOOR[0], thickness=t),
        L._wall("side_room_w_n", ROOM_X, DOOR[1], ROOM_X, DEPTH, thickness=t),
        L._wall("side_room_s", ROOM_X, ROOM_Y, W, ROOM_Y, thickness=t),
        # Columns of the shell.
        *[L.Box(f"column_{k}", "column", xy, (0.4, 0.4, L.WALL_H)) for k, xy in enumerate(((4.5, 4.0), (8.5, 4.0), (4.5, 8.0), (8.5, 8.0)))],
        # Window openings (bright panels in the walls; daylight in the "site" lighting).
        L.Box("window_n1", "window", (3.4, DEPTH - 0.04), (2.4, 0.06, 1.4), z0=0.9),
        L.Box("window_n2", "window", (8.6, DEPTH - 0.04), (2.4, 0.06, 1.4), z0=0.9),
        L.Box("window_e", "window", (W - 0.04, 9.6), (0.06, 2.0, 1.4), z0=0.9),
        # Big bags.
        L.Box("bigbag_1", "bigbag", (12.3, 2.7), (0.9, 0.9, 0.95), yaw_deg=7),
        L.Box("bigbag_2", "bigbag", (12.1, 11.4), (0.9, 0.9, 1.0), yaw_deg=-5),
    ]


def distractors() -> list[L.Box]:
    return [
        D.staircase("staircase_1", (W - 2.8, 1.0), 180.0),
        D.make("scaffold", "scaffold_1", (0.06, 9.7), 0.0),
        D.make("shelf", "shelf_1", (W - 0.21, 9.6 - 1.5), 180.0),
        D.make("mesh_fence", "fence_1", (2.95, 3.3), 0.0),
        D.make("trestle", "trestle_1", (7.4, 9.4), -90.0),
        D.make("pallet_on_edge", "pallet_edge_1", (13.1, ROOM_Y - 0.075 - 0.08), -90.0),
        D.make("radiator", "radiator_1", (0.06, 11.1), 0.0),
        D.make("slatted_chair", "chair_1", (12.3, 7.7), 0.0),
        D.make("brick_stack", "bricks_1", (13.2, 11.3), -90.0),
        D.make("cement_bags", "cement_1", (10.2, 7.6), 0.0),
        D.make("ibc", "ibc_1", (1.2, 8.3), 0.0),
        D.make("cable_drum", "drum_1", (5.6, 4.9), 0.0),
        D.make("wheelbarrow", "barrow_1", (9.6, 2.6), 0.0),
        D.make("toolbox", "toolbox_1", (12.2, 10.6), 0.0),
        D.make("cone", "cone_1", (11.9, 6.3), 0.0),
        D.make("cone", "cone_2", (11.9, 5.7), 0.0),
        D.make("site_barrier", "barrier_1", (14.6, 2.1), 90.0),
        D.make("formwork", "formwork_1", (0.25, 4.2), 0.0),
    ]


def fixtures() -> list[Fixture]:
    return [Fixture("fx_exit_door_1", "exit_door", (0.0, 6.0), 0.0),
            Fixture("fx_extinguisher_1", "extinguisher", (10.9, DEPTH), -90.0),
            Fixture("fx_first_aid_1", "first_aid", (ROOM_X - 0.075, 7.8), 180.0),
            Fixture("fx_exit_sign_1", "exit_sign", (W, 3.6), 180.0)]


def walkers() -> tuple:
    """Two workers walking up and down the hall (sim/people.py)."""
    from .people import OUTFITS, Walker
    return (Walker("worker_a", ((3.4, 1.6), (3.4, 10.3)), speed=1.0, dwell_s=4.0, vest_rgba=OUTFITS[0][0], helmet_rgba=OUTFITS[0][1]),
            Walker("worker_b", ((11.0, 1.8), (11.0, 6.6)), speed=0.9, dwell_s=6.0, start_m=2.0, vest_rgba=OUTFITS[1][0],
                   helmet_rgba=OUTFITS[1][1]))


def construction_site() -> L.Site:
    s = H.site("Construction site (shell, hall + side room)", W, DEPTH, ladders=ladders(), boxes=boxes(),
               distractors=distractors(), fixtures=fixtures(), start=(5.2, 7.0, 0.0))
    return dataclasses.replace(s, lighting="site", style="construction")
