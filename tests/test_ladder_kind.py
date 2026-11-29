import math
"""The kind of ladder from geometry, one record per two-sided ladder, the evidence photo."""
import numpy as np

from ssp import geometry as G
from ssp.tracker import STEP_MERGE_M, STOOL_MAX_HEIGHT_M, Sighting, Track, merge_two_sided, pick_evidence

TWO = G.Shape(a_frame=True, why="a second half behind the near one", width_low_m=0.5, back_gap_m=1.2)
SIDE = G.Shape(a_frame=True, why="a triangle seen from the side", width_low_m=1.0, width_top_m=0.2)
WALL = G.Shape(a_frame=False, why="one half, its top 0.05 m from the wall behind it", width_low_m=0.45, wall_gap_m=0.05)
NOTHING = G.Shape(width_low_m=0.45)


def view(frame, position, shape, top=1.9, angle=68.0, whole=True, box=(400, 100, 600, 600), sharp=100.0, rng=2.0):
    m = G.SceneMeasurement(True, angle_deg=angle, sigma_deg=2.0, top_height_m=top, range_m=rng, planar=True, shape=shape)
    s = Sighting(frame, 0.0, box, 0.8, position, rng, m)
    s.whole, s.sharpness = whole, sharp
    return s


def track(number, position, shapes, **kw):
    return Track(number, [view(f"t{number}_{k}", position, sh, **kw) for k, sh in enumerate(shapes)])


def test_the_kind_of_ladder_needs_positive_evidence_and_is_unknown_otherwise():
    assert track(1, (0, 0), [TWO, TWO, NOTHING, NOTHING]).shape()[0] == "step"
    assert track(1, (0, 0), [SIDE, SIDE, SIDE]).shape()[0] == "step"
    assert track(1, (0, 0), [WALL, WALL, WALL, NOTHING]).shape()[0] == "leaning"
    # Not seen to be two-sided is not "leaning": the far half is easily hidden.
    assert track(1, (0, 0), [NOTHING] * 8).shape()[0] == "unknown"
    assert track(1, (0, 0), [TWO, NOTHING, NOTHING, NOTHING]).shape()[0] == "unknown"       # one view is not enough
    assert track(1, (0, 0), [WALL, WALL, WALL, TWO]).shape()[0] == "unknown"                # a wall and a second half: contradiction
    assert track(1, (0, 0), [WALL, WALL]).shape()[0] == "unknown"
    assert track(1, (0, 0), [TWO]).shape()[0] == "unknown"                                  # too few close views at all


def test_a_low_thing_is_a_stool_unless_its_top_was_cut_off_by_the_picture():
    assert STOOL_MAX_HEIGHT_M == 1.0
    assert track(1, (0, 0), [NOTHING] * 4, top=0.6).shape()[0] == "stool"
    assert track(1, (0, 0), [TWO, TWO, TWO], top=0.7).shape()[0] == "stool"                 # a two-sided stool is still a stool
    assert track(1, (0, 0), [NOTHING] * 4, top=0.6, whole=False).shape()[0] == "unknown"    # the top may be outside the picture
    assert track(1, (0, 0), [NOTHING] * 4, top=1.05).shape()[0] == "unknown"


def test_two_tracks_of_one_two_sided_ladder_become_one_record():
    assert STEP_MERGE_M == 1.5
    front, side = track(1, (1.2, -0.2), [TWO] * 6), track(3, (1.0, -1.5), [SIDE] * 3)
    stool = track(2, (3.5, -4.0), [NOTHING] * 5, top=0.6)
    merged = merge_two_sided([front, stool, side])
    assert [t.track_id for t in merged] == [1, 2] and len(merged[0].sightings) == 9 and merged[0].merged_from == [3]
    assert len(front.sightings) == 6                                                        # the tracker's own tracks are left alone
    assert merged[0].shape()[0] == "step"
    # Further apart than a ladder is long: two ladders.
    assert len(merge_two_sided([front, track(3, (1.2, -1.9), [SIDE] * 3)])) == 2
    # Only one of the two is known to be two-sided: not merged.
    assert len(merge_two_sided([front, track(3, (1.0, -1.5), [NOTHING] * 3)])) == 2


def test_two_step_ladders_side_by_side_stay_two_when_one_picture_shows_both():
    a, b = track(1, (1.2, -0.2), [TWO] * 4), track(2, (1.0, -1.2), [TWO] * 4)
    assert len(merge_two_sided([a, b])) == 1                                                # never in one picture: taken as one
    b.sightings[0].frame = a.sightings[2].frame                                             # one frame with both in it
    assert len(merge_two_sided([a, b])) == 2


def test_the_evidence_photo_is_whole_then_largest_then_sharpest():
    assert pick_evidence([(100.0, 5.0, "small"), (1000.0, 1.0, "largest"), (950.0, 9.0, "nearly as large and sharper")]) == "nearly as large and sharper"
    assert pick_evidence([(1000.0, 1.0, "largest"), (800.0, 9.0, "clearly smaller")]) == "largest"
    t = Track(1, [view("cut", (0, 0), NOTHING, whole=False, box=(0, 0, 900, 720), sharp=900.0),
                  view("small", (0, 0), NOTHING, box=(500, 300, 560, 420), sharp=500.0),
                  view("large_soft", (0, 0), NOTHING, box=(400, 100, 600, 600), sharp=50.0),
                  view("large_sharp", (0, 0), NOTHING, box=(400, 100, 598, 595), sharp=300.0)])
    assert t.best.frame == "large_sharp"
    assert t.full_view is True
    # No picture shows it whole: the one cut off on the fewest sides, then the largest, then the sharpest. It does not fail.
    def cut(frame, sides, box, sharp):
        s = view(frame, (0, 0), NOTHING, whole=False, box=box, sharp=sharp)
        s.cut_sides = sides
        return s
    partial = Track(2, [cut("top_and_bottom", 2, (300, 0, 900, 720), 900.0), cut("top_small", 1, (500, 0, 600, 300), 500.0),
                        cut("top_large", 1, (400, 0, 700, 600), 100.0), cut("top_large_sharp", 1, (400, 0, 700, 590), 300.0)])
    assert partial.best.frame == "top_large_sharp" and partial.full_view is False
    assert Track(3, [Sighting("unrated", 0.0, (0, 0, 9, 9), 0.8, (0, 0), 2.0)]).full_view is None      # nobody looked: no note


def test_a_candidate_at_the_image_border_is_never_vetoed_as_staircase():
    from ssp.detector import is_staircase, keep_ladders, touches_border
    size = (720, 1280)                                                  # height, width
    assert touches_border((1.0, 424.4, 404.0, 718.8), size) and touches_border((939.9, 399.7, 1279.1, 717.9), size)
    assert not touches_border((650.8, 108.2, 1027.7, 559.2), size) and not touches_border((0, 0, 10, 10), None)
    # The step stool's close-ups of conferenceRoomNew (ladder score, staircase score): kept now.
    assert not is_staircase(0.703, 0.815, box=(1.0, 424.4, 404.0, 718.8), size=size)
    assert is_staircase(0.703, 0.815) and is_staircase(0.629, 0.885, box=(650.8, 108.2, 1027.7, 559.2), size=size)
    found, rows = keep_ladders([(1.0, 424.4, 404.0, 718.8), (650.8, 108.2, 1027.7, 559.2)], [0.703, 0.629],
                               [(1.0, 424.4, 404.0, 718.8), (650.8, 108.2, 1027.7, 559.2)], [0.815, 0.885], size=size)
    assert [r["fate"] for r in rows] == ["ladder", "staircase"] and [r["at_border"] for r in rows] == [True, False] and len(found) == 1


def test_two_halves_that_meet_at_the_top_are_seen_and_a_wall_is_not_taken_for_one():
    rng = np.random.default_rng(0)
    up = np.array([0.0, -1.0, 0.0])                                        # optical frame: y points down, the floor is level

    def scene(back):
        h = rng.uniform(0.05, 1.9, 4000)
        side = rng.uniform(-0.22, 0.22, 4000)
        near = np.stack([side, 1.0 - h, 2.0 + 0.25 * h], axis=1)           # the near half goes away with height
        if back == "half":
            far = np.stack([side, 1.0 - h, 2.95 - 0.25 * h], axis=1)       # the far half comes nearer; they meet at 1.9 m
        else:
            far = np.stack([rng.uniform(-0.6, 0.6, 4000), 1.0 - h, np.full(4000, 2.55)], axis=1)   # a wall at the top
        points = np.vstack([near, far]) + rng.normal(0, 0.005, (8000, 3))
        mask = np.arange(8000) < 4000
        return points, 1.0 - points[:, 1], mask

    points, heights, mask = scene("half")
    shape = G.ladder_shape(points, heights, up, mask, np.zeros(8000, bool))
    assert shape.a_frame is True and abs(shape.back_meet_m - 1.9) < 0.15 and abs(shape.back_gap_m - 0.95) < 0.1
    points, heights, mask = scene("wall")
    shape = G.ladder_shape(points, heights, up, mask, ~mask)
    assert shape.a_frame is False and abs(shape.wall_gap_m - 0.08) < 0.1
    # The same wall, not recognised as one: its distance does not change with height, so it is not a second half.
    assert G.ladder_shape(points, heights, up, mask, np.zeros(8000, bool)).a_frame is None


# ------------------------------------------------------------------ the kind of ladder with the LiDAR map
def _cells(xs, ys, zs):
    g = np.meshgrid(xs, ys, zs, indexing="ij")
    return np.stack([a.ravel() for a in g], axis=1)


def _seen(number, shapes, top=1.9, n=4):
    """A track at (2, 0) seen from the origin: leaning at 68 deg, so its top is 0.77 m behind its foot."""
    t = Track(number, [view(f"m{number}_{k}", (2.0, 0.0), sh, top=top) for k, sh in zip(range(n), shapes * n)])
    for s in t.sightings:
        s.robot_xy = (0.0, 0.0)
    return t


def test_a_wall_behind_the_top_makes_a_one_plane_ladder_leaning_and_free_standing_with_deep_feet_a_step_ladder():
    from ssp import maptype
    far = _cells(np.arange(7.0, 7.1, 0.05), np.arange(-2, 2, 0.05), np.arange(0.3, 2.0, 0.05))          # the room goes on
    wall = _cells(np.arange(2.85, 2.95, 0.05), np.arange(-2, 2, 0.05), np.arange(0.0, 2.6, 0.05))       # 0.1 m behind the top
    feet_line = _cells(np.arange(2.0, 2.1, 0.05), np.arange(-0.25, 0.25, 0.05), np.arange(0.1, 0.45, 0.05))
    feet_both = np.vstack([feet_line, feet_line + [1.1, 0, 0]])
    top_xy, u, height = maptype.top_of(_seen(1, [NOTHING]))
    assert abs(top_xy[0] - (2.0 + 1.9 / np.tan(np.radians(68.0)))) < 0.01 and abs(top_xy[1]) < 1e-9 and height == 1.9
    assert maptype.surface_behind(np.vstack([wall, far]), top_xy, u)[0] is True
    assert maptype.surface_behind(far, top_xy, u)[0] is False                    # the LiDAR saw past the ladder
    assert maptype.surface_behind(feet_line, top_xy, u)[0] is None               # the map does not reach
    assert maptype.kind(_seen(1, [NOTHING]), np.vstack([wall, feet_line]))[0] == "leaning"
    assert maptype.kind(_seen(1, [NOTHING]), np.vstack([far, feet_both]))[0] == "step"
    assert maptype.kind(_seen(1, [NOTHING]), np.vstack([far, feet_line]))[0] == "unknown"     # free-standing, but no depth at the feet
    assert maptype.kind(_seen(1, [NOTHING]), None)[0] == "unknown"                            # no map: the views alone
    # The views and the map must not contradict each other.
    assert maptype.kind(_seen(1, [TWO]), np.vstack([far, feet_both]))[0] == "step"
    assert maptype.kind(_seen(1, [TWO]), np.vstack([wall, feet_line]))[0] == "step"           # two planes: the wall does not make it lean
    assert maptype.kind(_seen(1, [WALL]), np.vstack([far, feet_both]))[0] == "unknown"        # views: leaning, map: step
    assert maptype.kind(_seen(1, [NOTHING], top=0.7), np.vstack([wall, feet_line]))[0] == "stool"
    # A ladder cut off by every picture: its visible top says nothing, neither "stool" nor where a wall would be.
    cut = _seen(1, [NOTHING], top=0.9)
    for sighting in cut.sightings:
        sighting.whole, sighting.cut_sides = False, 1
    assert maptype.top_of(cut) is None and maptype.kind(cut, np.vstack([wall, feet_line]))[0] == "unknown"


def test_one_box_where_two_were_expected_merges_a_step_ladder_with_its_unnamed_other_half():
    """Second rule of merge_two_sided: 1.58 m apart (over STEP_MERGE_M), one track not seen to be
    two-sided. Merged only when the camera looked at both places and boxed one."""
    def looking(t, robot_xy, yaw):
        for s in t.sightings:
            s.robot_xy, s.robot_yaw = robot_xy, yaw
        return t
    TALL = G.Shape(a_frame=True, why="a second half behind the near one", width_low_m=0.5, back_gap_m=1.6)   # halves 1.6 m apart at the floor
    half = looking(track(1, (1.9, -1.8), [TALL] * 4), (0.0, 0.0), -0.8)                 # two-sided: "step"
    other = looking(track(2, (2.6, -0.4), [NOTHING] * 6), (0.0, 0.0), -0.4)             # "unknown"; the place of 1 is 22 deg off axis
    assert math.dist(half.position, other.position) > STEP_MERGE_M
    assert len(merge_two_sided([half, other])) == 1
    away = looking(track(2, (2.6, -0.4), [NOTHING] * 6), (0.0, 0.0), 1.2)               # camera turned away from the place of 1 ...
    half_away = looking(track(1, (1.9, -1.8), [TALL] * 4), (0.0, 0.0), -2.4)            # ... and from the place of 2
    assert len(merge_two_sided([half_away, away])) == 2                                 # no frame had both places in view: not merged
    no_pose = track(2, (2.6, -0.4), [NOTHING] * 6)                                      # no robot pose: the rule cannot fire
    assert len(merge_two_sided([track(1, (1.9, -1.8), [TALL] * 4), no_pose])) == 2


def test_a_vertical_narrow_track_with_a_label_on_it_stays_a_ladder():
    from ssp.tracker import Tracker
    upright = G.Shape(width_low_m=0.45)
    t = Track(1, [view(f"u{k}", (2.0, 0.0), upright, angle=88.0) for k in range(4)])
    for s in t.sightings:
        s.measurement.width_m = 0.45
    tracker = Tracker()
    tracker.tracks.append(t)
    assert t.vertical_structure() and tracker.confirmed(2) == [] and tracker.rejected_as_vertical(2) == [t]      # a column
    tracker.known_ladders.add(1)                                                                                 # an inspection label was found on it
    assert tracker.confirmed(2) == [t] and tracker.rejected_as_vertical(2) == []


def test_two_tracks_of_unknown_kind_are_one_ladder_when_the_camera_saw_one_box_where_two_were_expected():
    def looking(t, robot_xy, yaw):
        for s in t.sightings:
            s.robot_xy, s.robot_yaw = robot_xy, yaw
        return t
    a = looking(track(1, (2.0, 0.3), [NOTHING] * 5), (0.0, 0.0), 0.0)
    b = looking(track(2, (2.2, -0.4), [NOTHING] * 3), (0.0, 0.0), 0.0)
    assert len(merge_two_sided([a, b])) == 1
    far = looking(track(2, (2.2, -3.0), [NOTHING] * 3), (0.0, 0.0), 0.0)       # 3.3 m apart: two ladders
    assert len(merge_two_sided([a, far])) == 2


def test_two_halves_boxed_in_one_frame_but_both_cut_by_the_border_do_not_prove_two_ladders():
    """tour3, sensors_28nov_night: close to a two-sided ladder each half got a box, its top above the picture."""
    def looking(t, robot_xy, yaw):
        for s in t.sightings:
            s.robot_xy, s.robot_yaw = robot_xy, yaw
        return t

    def pair():
        return (looking(track(1, (2.0, 0.3), [NOTHING] * 5), (0.0, 0.0), 0.0),
                looking(track(2, (2.2, -0.4), [NOTHING] * 3), (0.0, 0.0), 0.0))
    a, b = pair()
    a.sightings.append(view("close", (2.0, 0.3), NOTHING, whole=False))
    b.sightings.append(view("close", (2.2, -0.4), NOTHING, whole=False))
    assert len(merge_two_sided([a, b])) == 1
    a, b = pair()                                         # one of the two whole in that frame: two ladders, as before
    a.sightings.append(view("apart", (2.0, 0.3), NOTHING, whole=True))
    b.sightings.append(view("apart", (2.2, -0.4), NOTHING, whole=False))
    assert len(merge_two_sided([a, b])) == 2
