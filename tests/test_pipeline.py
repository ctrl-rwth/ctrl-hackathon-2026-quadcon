"""The pipeline's bookkeeping: the tracker and the fusing of several views of one ladder."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from ssp.patrol import LabelReading, Patrol
from ssp.record import Sticker
from ssp.tracker import Sighting, Track, Tracker


# ------------------------------------------------------------------ tracker
def sighting(x, y, conf=0.8, rng=2.0, frame="f", robot=(0.0, 0.0), measurement=None, facing=None):
    return Sighting(frame, 0.0, (0, 0, 10, 10), conf, (x, y), rng, measurement, robot_xy=robot, facing=facing)


def test_sightings_of_one_ladder_merge_and_two_ladders_stay_apart():
    t = Tracker()
    for dx in (0.0, 0.2, -0.15, 0.3):
        t.add(sighting(5.0 + dx, 2.0))
    for dx in (0.0, 0.1, 0.05):
        t.add(sighting(8.0 + dx, 2.0))
    t.add(sighting(12.0, 9.0))                               # seen once: not a ladder yet
    tracks = t.confirmed()
    assert len(tracks) == 2
    assert sorted(round(tr.position[0]) for tr in tracks) == [5, 8]


def test_sightings_without_a_position_or_from_too_far_are_not_tracked():
    t = Tracker()
    assert t.add(Sighting("f", 0.0, (0, 0, 1, 1), 0.9, None, None)) is None
    assert t.add(sighting(1.0, 1.0, rng=7.0)) is None
    assert not t.tracks


def test_tracks_that_drift_onto_the_same_spot_are_merged():
    t = Tracker()
    for x in (2.0, 2.0, 2.0):
        t.add(sighting(x, 0.0))
    for x in (3.0, 3.0, 3.0, 2.3, 2.3, 2.3, 2.3):            # starts as a second track, settles next to the first
        t.add(sighting(x, 0.0))
    assert len(t.confirmed()) == 1


def test_two_halves_of_a_two_sided_ladder_are_one_ladder():
    t = Tracker()
    for _ in range(3):                                       # front half, seen from +x, faces +x
        t.add(sighting(5.5, 3.0, facing=0.0, robot=(7.5, 3.0)))
    for _ in range(3):                                       # rear half, 1 m behind, faces -x
        t.add(sighting(4.5, 3.0, facing=math.pi, robot=(2.5, 3.0)))
    assert len(t.tracks) == 2 and len(t.confirmed()) == 1


def test_two_ladders_side_by_side_facing_the_same_way_are_not_merged():
    t = Tracker()
    for _ in range(3):
        t.add(sighting(5.0, 3.0, facing=0.0))
    for _ in range(3):
        t.add(sighting(5.0, 4.0, facing=0.05))
    assert len(t.confirmed()) == 2


def test_track_id_is_never_reused_after_a_merge():
    t = Tracker()
    for _ in range(3):
        t.add(sighting(5.5, 3.0, facing=0.0))
        t.add(sighting(4.5, 3.0, facing=math.pi))
    other = t.add(sighting(10.0, 3.0))
    t.merge_close()
    assert [track.track_id for track in t.tracks] == [1, other.track_id]
    new = t.add(sighting(15.0, 3.0))
    assert new.track_id > other.track_id


def test_a_vertical_structure_is_not_a_ladder():
    column = lambda: SimpleNamespace(valid=True, angle_deg=89.3, sigma_deg=1.5, width_m=0.4)
    steep = lambda: SimpleNamespace(valid=True, angle_deg=81.0, sigma_deg=1.5, width_m=0.4)
    side_view = lambda: SimpleNamespace(valid=True, angle_deg=89.0, sigma_deg=1.5, width_m=1.0)
    t = Tracker()
    for _ in range(4):
        t.add(sighting(1.0, 1.0, measurement=column()))
    for _ in range(4):
        t.add(sighting(6.0, 1.0, measurement=steep()))       # a too steep ladder stays
    for _ in range(4):
        t.add(sighting(11.0, 1.0, measurement=side_view()))  # a two-sided ladder seen from the side stays
    for k in range(4):                                       # vertical in most views but not in all: stays
        t.add(sighting(16.0, 1.0, measurement=column() if k else steep()))
    t.add(sighting(21.0, 1.0, measurement=column()))         # one measurement is not enough to drop anything
    t.add(sighting(21.0, 1.0)); t.add(sighting(21.0, 1.0))
    assert [round(tr.position[0]) for tr in t.confirmed()] == [6, 11, 16, 21]
    assert [round(tr.position[0]) for tr in t.rejected_as_vertical()] == [1]


def test_view_directions_come_from_where_the_ladder_was_seen():
    tr = Track(1)
    for _ in range(5):
        tr.sightings.append(sighting(5.0, 5.0, conf=0.9, robot=(8.0, 5.0)))       # from +x, often and confidently
    tr.sightings.append(sighting(5.0, 5.0, conf=0.3, robot=(5.0, 8.0)))           # once from +y
    dirs = tr.view_directions()
    assert dirs[0] == pytest.approx(0.0, abs=0.01) and dirs[1] == pytest.approx(math.pi / 2, abs=0.01)


# ------------------------------------------------------------------ fusing
def m(angle=None, sigma=1.5, base=0.0, slab=False, valid=True, n=1000, doubt=False):
    return SimpleNamespace(valid=valid, angle_deg=angle, sigma_deg=sigma, base_height_m=base, stands_on_slab=slab, n_points=n,
                           base_doubt=doubt, fill=None)


def track_of(*measurements):
    tr = Track(1)
    for k, me in enumerate(measurements):
        tr.sightings.append(sighting(1.0, 1.0, frame=f"{k:06d}", measurement=me))
    return tr


def test_angle_fusion_ignores_bad_views_and_keeps_the_best_sigma():
    a = Patrol.fuse_angle(track_of(m(70.2, 1.5), m(69.8, 1.6), m(55.0, 25.0), m(None), m(71.0, 1.5, valid=False)))
    assert a.value_deg == pytest.approx(70.0, abs=0.2) and a.sigma_deg == 1.5 and a.view == "2 views"
    assert Patrol.fuse_angle(track_of(m(None))).value_deg is None


def test_views_that_contradict_each_other_give_no_angle():
    """Five views of the ladder and one of the shelf beside it, merged into one track."""
    a = Patrol.fuse_angle(track_of(m(68.2, 1.6), m(68.5, 1.5), m(67.9, 1.7), m(68.4, 1.5), m(68.0, 1.6), m(88.8, 3.0)))
    assert a.value_deg is None and a.sigma_deg is None and "disagree (68 to 89 deg)" in a.view
    near = Patrol.fuse_angle(track_of(m(64.3, 1.5), m(70.2, 1.6)))               # 6 deg apart: the two halves of one real ladder
    assert near.value_deg == pytest.approx(67.1, abs=0.3)


def test_base_height_fusion_is_careful_in_both_directions():
    floor, slab, unknown = m(base=0.0), m(base=0.145, slab=True), m(base=None)
    assert Patrol.fuse_base(track_of(floor, floor, floor))[0] == 0.0
    assert Patrol.fuse_base(track_of(floor, floor))[0] is None                 # twice is not enough for "on the floor"
    assert Patrol.fuse_base(track_of(slab, slab, floor, floor, floor))[0] == pytest.approx(0.145)
    assert Patrol.fuse_base(track_of(slab, floor))[0] == pytest.approx(0.145)  # one raised view, floor not established
    assert Patrol.fuse_base(track_of(slab, floor, floor, floor))[0] is None    # contradiction: no answer
    assert Patrol.fuse_base(track_of(unknown, unknown))[0] is None
    # A pallet seen from its narrow side looks like floor contact. One view that shows something
    # wide down there is enough to take "on the floor" back; it does not undo a seen pallet top.
    wide = m(base=None, doubt=True)
    height, why = Patrol.fuse_base(track_of(floor, floor, floor, floor, floor, wide))
    assert height is None and "pallet" in why
    assert Patrol.fuse_base(track_of(slab, slab, wide))[0] == pytest.approx(0.145)


def test_an_angle_from_a_single_view_gets_twice_the_uncertainty():
    assert Patrol.fuse_angle(track_of(m(63.0, 3.0))).sigma_deg == 6.0
    assert Patrol.fuse_angle(track_of(m(63.0, 3.0), m(64.0, 3.0))).sigma_deg == 3.0


def reading(month=None, year=None, conf=0.9, **flags):
    if month:
        return LabelReading(Sticker(found=True, readable=True, next_month=month, next_year=year, confidence=conf))
    return LabelReading(Sticker(found=True, readable=flags.pop("readable", False), **flags))


def test_label_fusion_needs_two_agreeing_readings():
    two, photos = Patrol.fuse_label([(reading(5, 2027, 0.95), "a.jpg"), (reading(5, 2027, 0.85), "b.jpg")])
    assert (two.sticker.next_month, two.sticker.next_year, two.sticker.readable) == (5, 2027, True)
    assert two.sticker.confidence == 0.85 and two.sticker.evidence == ["a.jpg", "b.jpg"]
    differ, _ = Patrol.fuse_label([(reading(5, 2027), "a.jpg"), (reading(6, 2027), "b.jpg")])
    assert differ.sticker.readable is False and differ.sticker.next_month is None and "disagree" in differ.note
    single, _ = Patrol.fuse_label([(reading(5, 2027), "a.jpg")])
    assert single.sticker.readable is False and "only one reading" in single.note
    assert Patrol.fuse_label([])[0] is None


def test_label_fusion_keeps_states_and_drops_contradicting_fields():
    dirty, _ = Patrol.fuse_label([(reading(dirty=True), "a.jpg"), (reading(), "b.jpg")])
    assert dirty.sticker.dirty and not dirty.sticker.readable
    empty, _ = Patrol.fuse_label([(reading(readable=True, grid_empty=True), "a.jpg")])
    assert empty.sticker.grid_empty and empty.sticker.readable
    a, b = reading(5, 2027), reading(5, 2027)
    a.inventory_number, b.inventory_number = "INV-1", "INV-7"
    a.manufacturer, b.manufacturer = "Nordholm", None
    fused, _ = Patrol.fuse_label([(a, "a.jpg"), (b, "b.jpg")])
    assert fused.inventory_number is None and fused.manufacturer == "Nordholm"


# ------------------------------------------------------------------ several looks at one ladder
def test_one_look_is_enough_for_an_item_and_a_defect_is_never_cancelled():
    from ssp import patrol
    from ssp.record import DEFECT, OK, UNCERTAIN, Check
    assert patrol.MIN_OK_LOOKS == 1                                                            # the team's rule
    a = {"RAILS_DAMAGE": Check(OK, "", 0.9, ["a.jpg"], "vlm"), "FEET_COMPLETE": Check(UNCERTAIN, "no clear view", 0.4, ["a.jpg"], "vlm"),
         "RUNGS_DAMAGE": Check(OK, "", 0.95, [], "vlm")}
    b = {"RAILS_DAMAGE": Check(DEFECT, "bent", 0.6, ["b.jpg"], "vlm"), "FEET_COMPLETE": Check(OK, "", 0.9, ["b.jpg"], "vlm")}
    one = Patrol.fuse_items([a])
    assert one["RAILS_DAMAGE"].status == OK and one["RAILS_DAMAGE"].confidence == 0.9 and one["RAILS_DAMAGE"].evidence == ["a.jpg"]
    assert one["FEET_COMPLETE"].status == UNCERTAIN
    assert one["RUNGS_DAMAGE"].status == UNCERTAIN and "no photo" in one["RUNGS_DAMAGE"].note   # an "ok" without a photo does not count
    two = Patrol.fuse_items([a, b])
    assert two["RAILS_DAMAGE"].status == DEFECT and two["RAILS_DAMAGE"].note == "bent"          # not cancelled by the look that missed it
    assert two["FEET_COMPLETE"].status == OK


def test_with_the_look_count_raised_an_item_passes_only_when_two_independent_looks_say_so(monkeypatch):
    from ssp import patrol
    from ssp.record import DEFECT, OK, UNCERTAIN, Check
    monkeypatch.setattr(patrol, "MIN_OK_LOOKS", 2)
    a = {"RAILS_DAMAGE": Check(OK, "", 0.9, ["a.jpg"], "vlm"), "FITTINGS_DAMAGE_CORROSION": Check(OK, "", 0.8, ["a.jpg"], "vlm"),
         "RUNGS_DAMAGE": Check(OK, "", 0.95, ["a.jpg"], "vlm"), "FEET_COMPLETE": Check(UNCERTAIN, "no clear view", 0.4, ["a.jpg"], "vlm")}
    b = {"RAILS_DAMAGE": Check(OK, "", 0.75, ["b.jpg"], "vlm"), "FITTINGS_DAMAGE_CORROSION": Check(DEFECT, "rust", 0.85, ["b.jpg"], "vlm"),
         "FEET_COMPLETE": Check(OK, "", 0.9, ["b.jpg"], "vlm")}
    one = Patrol.fuse_items([a])
    assert {c.status for c in one.values()} == {UNCERTAIN} and "2 independent looks" in one["RAILS_DAMAGE"].note
    assert Patrol.fuse_items([a, a])["RAILS_DAMAGE"].status == UNCERTAIN
    two = Patrol.fuse_items([a, b])
    assert two["RAILS_DAMAGE"].status == OK and two["RAILS_DAMAGE"].confidence == 0.75          # the weaker of the two
    assert two["RAILS_DAMAGE"].evidence == ["a.jpg", "b.jpg"]
    assert two["FITTINGS_DAMAGE_CORROSION"].status == DEFECT and two["FITTINGS_DAMAGE_CORROSION"].note == "rust"   # not cancelled by the look that missed it
    assert two["RUNGS_DAMAGE"].status == UNCERTAIN                                             # the second look did not report it
    assert two["FEET_COMPLETE"].status == UNCERTAIN                                            # ok once, unclear once
    assert Patrol.fuse_items([]) == {}


def test_appearance_fields_that_two_looks_contradict_stay_open():
    from ssp.patrol import Appearance
    out, notes = Patrol.fuse_appearance([Appearance("step", "aluminium", 6, "standing"), Appearance("step", None, 7, "standing")])
    assert (out.ladder_type, out.material, out.rung_count, out.setup) == ("step", "aluminium", None, "standing")
    assert notes == ["rung count: looks disagree (6, 7)"]


# ------------------------------------------------------------------ Grounding DINO boxes -> ladders
def test_a_dino_candidate_is_dropped_only_if_a_staircase_box_on_the_same_thing_scores_clearly_higher():
    from ssp.detector import DINO_MATCH_IOU, DINO_NMS_IOU, DINO_OTHER_FLOOR, DINO_THRESHOLD, DINO_VETO_MARGIN, iou, is_staircase, keep_ladders, merge_boxes
    assert DINO_VETO_MARGIN == 0.1
    # The three ladders and the one staircase of our frames (ladder score, staircase score):
    assert not any(is_staircase(l, s) for l, s in ((0.907, 0.921), (0.743, 0.754), (0.856, 0.877)))
    assert is_staircase(0.629, 0.885) and not is_staircase(0.6, 0.7) and is_staircase(0.6, 0.71)
    assert DINO_NMS_IOU == 0.5 and DINO_MATCH_IOU == 0.5 and DINO_OTHER_FLOOR <= DINO_THRESHOLD
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0 and iou((0, 0, 10, 10), (10, 0, 20, 10)) == 0.0
    assert abs(iou((0, 0, 10, 10), (5, 0, 15, 10)) - 1 / 3) < 1e-9                  # 50 of 150
    boxes = [(0, 0, 100, 200),      # a ladder
             (5, 0, 100, 200),      # the same ladder again, weaker: merged
             (300, 0, 400, 200),    # the staircase, which "ladder ." also boxes
             (600, 0, 700, 200),    # a ladder with a weaker staircase box on it
             (900, 0, 1000, 200)]   # a ladder next to a strong staircase box that barely touches it
    scores = [0.80, 0.60, 0.55, 0.70, 0.60]
    assert merge_boxes(boxes, scores) == [0, 3, 4, 2]
    stairs = [(298, 0, 400, 200), (600, 0, 700, 190), (990, 0, 1200, 200)]
    stair_scores = [0.75, 0.65, 0.90]
    found, rows = keep_ladders(boxes, scores, stairs, stair_scores)
    assert [(d.box[0], d.conf) for d in found] == [(0.0, 0.80), (600.0, 0.70), (900.0, 0.60)]      # best first
    assert [r["fate"] for r in rows] == ["ladder", "merged into a better box", "staircase", "ladder", "ladder"]
    # Both scores are reported for every candidate; 0 = no staircase box overlaps it enough.
    assert [(r["ladder"], r["staircase"]) for r in rows] == [(0.8, 0.0), (0.6, 0.0), (0.55, 0.75), (0.7, 0.65), (0.6, 0.0)]


def test_a_staircase_box_that_covers_half_of_a_candidate_and_scores_higher_drops_it():
    from ssp.detector import keep_ladders
    found, rows = keep_ladders([(0, 0, 100, 200)], [0.8], [(0, 100, 100, 200)], [0.95])
    assert found == [] and rows[0]["fate"] == "staircase"
    found, _ = keep_ladders([(0, 0, 100, 200)], [0.8], [(0, 101, 100, 200)], [0.95])       # a little less than half: not the same thing
    assert len(found) == 1
    assert keep_ladders([], []) == ([], []) and len(keep_ladders([(0, 0, 1, 1)], [0.9])[0]) == 1    # no staircase pass: nothing vetoes
    found, rows = keep_ladders([(0, 0, 100, 200)], [0.8], [(0, 0, 100, 200)], [0.85])       # higher, but not by the margin: a ladder
    assert len(found) == 1 and rows[0]["staircase"] == 0.85
    assert keep_ladders([(0, 0, 100, 200)], [0.8], [(0, 0, 100, 200)], [0.85], veto_margin=0.0)[0] == []


def test_the_detector_sees_every_third_frame_while_walking_and_every_frame_while_standing():
    from ssp.interfaces import Observation
    from ssp.patrol import FrameSampler
    obs = lambda k, x, yaw=0.0, pose=True: Observation(f"f{k}", k / 15.0, None, None, (1, 1, 0, 0), (x, 0.0, yaw) if pose else None)
    walking = FrameSampler(3)                                                     # 15 frames a second, 0.5 m/s
    assert [walking.use(obs(k, 0.5 * k / 15.0)) for k in range(12)] == [True, False, False] * 4
    standing = FrameSampler(3)
    taken = [standing.use(obs(k, 1.0)) for k in range(15)]
    # Half a second has to pass before it can be said that the robot stands: until then every third frame.
    assert taken[:8] == [True, False, False, True, False, False, True, False] and all(taken[8:])
    assert standing.used == 10 and standing.standing == 7 and standing.seen == 15
    turning = FrameSampler(3)                                                     # on the spot, 0.3 rad/s: not standing
    assert [turning.use(obs(k, 1.0, 0.3 * k / 15.0)) for k in range(12)] == [True, False, False] * 4
    creeping = FrameSampler(3)                                                    # 0.04 m/s: below the limit, counts as standing
    assert all([creeping.use(obs(k, 0.04 * k / 15.0)) for k in range(20)][8:])
    blind = FrameSampler(3)                                                       # no pose: never standing
    assert [blind.use(obs(k, 1.0, pose=False)) for k in range(6)] == [True, False, False] * 2
