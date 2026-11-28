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
def m(angle=None, sigma=1.5, base=0.0, slab=False, valid=True, n=1000):
    return SimpleNamespace(valid=valid, angle_deg=angle, sigma_deg=sigma, base_height_m=base, stands_on_slab=slab, n_points=n)


def track_of(*measurements):
    tr = Track(1)
    for k, me in enumerate(measurements):
        tr.sightings.append(sighting(1.0, 1.0, frame=f"{k:06d}", measurement=me))
    return tr


def test_angle_fusion_ignores_bad_views_and_keeps_the_best_sigma():
    a = Patrol.fuse_angle(track_of(m(70.2, 1.5), m(69.8, 1.6), m(55.0, 25.0), m(None), m(71.0, 1.5, valid=False)))
    assert a.value_deg == pytest.approx(70.0, abs=0.2) and a.sigma_deg == 1.5 and a.view == "2 views"
    assert Patrol.fuse_angle(track_of(m(None))).value_deg is None


def test_base_height_fusion_is_careful_in_both_directions():
    floor, slab, unknown = m(base=0.0), m(base=0.145, slab=True), m(base=None)
    assert Patrol.fuse_base(track_of(floor, floor, floor))[0] == 0.0
    assert Patrol.fuse_base(track_of(floor, floor))[0] is None                 # twice is not enough for "on the floor"
    assert Patrol.fuse_base(track_of(slab, slab, floor, floor, floor))[0] == pytest.approx(0.145)
    assert Patrol.fuse_base(track_of(slab, floor))[0] == pytest.approx(0.145)  # one raised view, floor not established
    assert Patrol.fuse_base(track_of(slab, floor, floor, floor))[0] is None    # contradiction: no answer
    assert Patrol.fuse_base(track_of(unknown, unknown))[0] is None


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
