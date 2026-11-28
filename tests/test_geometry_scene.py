"""Ladder measurement in a scene: floor, wall and pallet around the ladder, as in a detector's box."""
import math

import numpy as np
import pytest

from ssp import geometry as G
from ssp.floor import Floor, level_floor

CAM_H = 0.77
RNG = np.random.default_rng(3)
MEASURED_FLOOR = Floor(np.array([0.0, -1.0, 0.0]), CAM_H)     # level camera, floor seen and fitted


def measure(points, floor=MEASURED_FLOOR, **kw):
    """measure_scene without the range limit: these scenes test the geometry, not the sensor."""
    return G.measure_scene(points, floor, max_range_m=10.0, **kw)


def to_camera(world: np.ndarray) -> np.ndarray:
    """World (x right, y away from the camera, z up; camera at height CAM_H) -> optical frame."""
    return np.column_stack([world[:, 0], CAM_H - world[:, 2], world[:, 1]])


def plane_patch(origin, a, b, n, noise=0.01):
    """n points on the parallelogram origin + s a + t b."""
    s, t = RNG.random(n), RNG.random(n)
    return np.asarray(origin) + np.outer(s, a) + np.outer(t, b) + RNG.normal(0, noise, (n, 3))


def bar(p0, p1, n, radius=0.02, noise=0.008):
    t = RNG.random(n)
    return np.asarray(p0) + np.outer(t, np.asarray(p1) - np.asarray(p0)) + RNG.normal(0, radius / 2 + noise, (n, 3))


def leaning_ladder(angle_deg, wall_y=3.0, length=3.0, width=0.42, base_z=0.0, n=4000):
    """Rails and rungs of a ladder whose top rests on the wall at y = wall_y."""
    a = math.radians(angle_deg)
    foot_y, top = wall_y - length * math.cos(a), length * math.sin(a)
    parts = []
    for x in (-width / 2, width / 2):
        parts.append(bar([x, foot_y, base_z], [x, wall_y, base_z + top], n // 3, radius=0.03))
    s = 0.28
    while s < length - 0.1:
        y, z = foot_y + s * math.cos(a), base_z + s * math.sin(a)
        parts.append(bar([-width / 2, y, z], [width / 2, y, z], n // 40))
        s += 0.28
    return np.vstack(parts)


def scene(angle_deg=70.0, wall_y=3.0, base_z=0.0, pallet=False, wall_points=20000, floor_points=8000, **kw):
    """What a box around a leaning ladder contains: far more wall and floor than ladder."""
    parts = [leaning_ladder(angle_deg, wall_y, base_z=base_z, **kw),
             plane_patch([-0.8, wall_y, 0.0], [1.6, 0, 0], [0, 0, 2.6], wall_points),          # the wall behind it
             plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, wall_y - 1.2, 0], floor_points)]   # the floor in front
    if pallet:
        foot_y = wall_y - 3.0 * math.cos(math.radians(angle_deg))
        y0 = foot_y - 0.4
        parts.append(plane_patch([-0.6, y0, base_z], [1.2, 0, 0], [0, 0.8, 0], 6000, noise=0.006))      # top
        parts.append(plane_patch([-0.6, y0, 0.0], [1.2, 0, 0], [0, 0, base_z], 1500, noise=0.006))      # front face
    return to_camera(np.vstack(parts))


@pytest.mark.parametrize("angle", [56.0, 65.0, 70.0, 75.0, 82.0])
def test_angle_is_measured_with_a_wall_behind_the_ladder(angle):
    m = measure(scene(angle))
    assert m.valid and m.planar, m.why_invalid
    assert m.angle_deg == pytest.approx(angle, abs=1.5)
    assert m.sigma_deg < 8.0
    assert m.base_height_m == 0.0 and not m.stands_on_slab


def test_nothing_is_measured_from_too_far_away_and_uncertainty_grows_with_range():
    far = G.measure_scene(scene(70.0, wall_y=4.5), MEASURED_FLOOR)          # ladder about 3.5 m away
    assert not far.valid and far.angle_deg is None and far.base_height_m is None and "too far" in far.why_invalid
    near = measure(scene(70.0, wall_y=2.3))                                  # about 1.3-2.3 m
    further = measure(scene(70.0, wall_y=3.4))
    assert near.sigma_deg < further.sigma_deg


def test_the_old_function_takes_the_wall_for_the_ladder():
    """The known weakness, kept as a test so that it stays documented: most points are wall."""
    pts = scene(70.0)
    old = G.measure_ladder(pts, np.array([0.0, -1.0, 0.0]))
    assert old.angle_deg > 85.0 or not old.valid
    new = measure(pts)
    assert new.angle_deg == pytest.approx(70.0, abs=1.5)


def test_ladder_on_a_pallet():
    m = measure(scene(70.0, base_z=0.144, pallet=True))
    assert m.valid and m.stands_on_slab
    assert m.base_height_m == pytest.approx(0.144, abs=0.02)
    assert m.angle_deg == pytest.approx(70.0, abs=2.0)


def test_a_ladder_on_the_floor_is_not_mistaken_for_one_on_a_pallet():
    for angle in (58.0, 70.0, 80.0):
        m = measure(scene(angle))
        assert not m.stands_on_slab and m.base_height_m == 0.0


def test_feet_out_of_view_give_no_base_height():
    pts = scene(70.0)
    world_z = CAM_H - pts[:, 1]
    m = measure(pts[world_z > 0.30])        # the image ends 30 cm above the floor
    assert m.valid and m.angle_deg == pytest.approx(70.0, abs=2.0)
    assert m.base_height_m is None and "feet not in view" in m.notes


def test_a_ladder_that_does_not_reach_the_floor_gets_no_base_height():
    """Either it stands on something small or only its upper part was caught: we do not guess."""
    ladder = leaning_ladder(70.0)
    ladder = ladder[ladder[:, 2] > 0.20]
    floor = plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, 1.8, 0], 8000)
    m = measure(to_camera(np.vstack([ladder, floor])))
    assert m.base_height_m is None and not m.stands_on_slab
    assert any("cannot tell what it stands on" in n for n in m.notes)


def test_of_a_two_sided_ladder_only_the_near_half_is_measured():
    """The far half is "behind" at every height, so it is dropped with the background. The angle
    is then the near half's; whether it is used is decided by the ladder's type, not by geometry."""
    front = leaning_ladder(70.0, wall_y=2.7, length=2.0)
    rear = leaning_ladder(78.0, wall_y=2.7, length=1.95)
    rear[:, 1] = 2 * 2.7 - rear[:, 1]                                   # mirror: leans the other way
    floor = plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, 2.4, 0], 8000)
    m = measure(to_camera(np.vstack([front, rear, floor])))
    assert m.valid and m.base_height_m == 0.0
    assert m.angle_deg is None or m.angle_deg == pytest.approx(70.0, abs=4.0)


def test_a_pallet_next_to_the_ladder_does_not_count():
    """The ladder stands on the floor; a pallet lies beside it. Feet are below the pallet top."""
    pts = scene(70.0)
    foot_y = 3.0 - 3.0 * math.cos(math.radians(70.0))
    beside = plane_patch([0.35, foot_y - 0.4, 0.144], [0.45, 0, 0], [0, 0.8, 0], 5000, noise=0.006)
    m = measure(np.vstack([pts, to_camera(beside)]))
    assert not m.stands_on_slab and m.base_height_m == 0.0


def test_measured_with_a_tilted_camera_when_the_floor_is_fitted():
    """Camera pitched 3 deg down and rolled 2 deg: with the true floor the angle is unchanged."""
    p, r = math.radians(3.0), math.radians(2.0)
    Rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    R = Rz @ Rx
    pts = scene(70.0) @ R.T
    tilted = Floor(R @ np.array([0.0, -1.0, 0.0]), CAM_H)
    assert measure(pts, tilted).angle_deg == pytest.approx(70.0, abs=1.5)
    # With the level assumption instead, the error is of the size of the tilt and sigma says so.
    wrong = measure(pts, level_floor(CAM_H))
    if wrong.valid and wrong.angle_deg is not None:
        assert abs(wrong.angle_deg - 70.0) < 5.0 and wrong.sigma_deg >= 3.0


def test_too_little_ladder_is_invalid_not_a_guess():
    wall = plane_patch([-0.8, 3.0, 0.0], [1.6, 0, 0], [0, 0, 2.6], 20000)
    floor = plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, 1.8, 0], 8000)
    m = measure(to_camera(np.vstack([wall, floor])))
    assert not m.valid and m.angle_deg is None


def test_connected_pieces_orders_by_size():
    a = RNG.normal(0, 0.02, (500, 3))
    b = RNG.normal(0, 0.02, (100, 3)) + [1.0, 0, 0]
    labels = G.connected_pieces(np.vstack([b, a]))
    assert set(labels[:100]) == {1} and set(labels[100:]) == {0}


def test_points_in_box_backprojects_and_grows():
    depth = np.full((100, 200), 2.0, np.float32)
    k = (100.0, 100.0, 100.0, 50.0)
    pts = G.points_in_box(depth, (90, 40, 110, 60), k)
    assert len(pts) == 400 and np.allclose(pts[:, 2], 2.0)
    assert pts[:, 0].min() == pytest.approx(-0.2) and pts[:, 0].max() == pytest.approx(0.18)
    assert len(G.points_in_box(depth, (90, 40, 110, 60), k, grow=0.5)) == 1600
    assert len(G.points_in_box(depth, (300, 40, 310, 60), k)) == 0


def test_a_pallet_seen_only_by_its_side_is_not_called_the_floor():
    """Camera too low and too far to see the pallet's top: only its front face is visible, right
    under the feet. It joins the ladder down to the floor. Saying "stands on the floor" here
    would hide a NOT_OK; anything but 0.0 is acceptable."""
    foot_y = 3.0 - 3.0 * math.cos(math.radians(70.0))
    parts = [leaning_ladder(70.0, base_z=0.144),
             plane_patch([-0.8, 3.0, 0.0], [1.6, 0, 0], [0, 0, 2.6], 20000),
             plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, foot_y - 0.03 - 1.2, 0], 8000),
             plane_patch([-0.6, foot_y - 0.03, 0.0], [1.2, 0, 0], [0, 0, 0.144], 3000, noise=0.006)]   # the pallet's front face
    m = measure(to_camera(np.vstack(parts)))
    assert m.base_height_m is None or m.base_height_m > 0.05
    assert m.base_doubt or m.stands_on_slab                 # and it says so, so that other views cannot conclude "floor"
    assert not measure(scene(70.0)).base_doubt              # a ladder on the bare floor raises no such doubt


def test_a_wide_squarish_patch_gives_no_angle():
    """A big bag in front of a ladder fills the box: a tilted patch about as wide as it is tall.
    Its tilt is not the ladder's angle."""
    bag = plane_patch([-0.5, 2.0, 0.0], [1.0, 0, 0], [0, 0.25, 0.95], 9000)                  # leans back 75 degrees
    floor = plane_patch([-0.8, 1.2, 0.0], [1.6, 0, 0], [0, 1.8, 0], 8000)
    wall = plane_patch([-0.8, 3.0, 0.0], [1.6, 0, 0], [0, 0, 2.6], 12000)
    m = measure(to_camera(np.vstack([bag, floor, wall])))
    assert m.angle_deg is None


# ------------------------------------------------------------------ gaps: a ladder or a solid surface
K = (600.0, 600.0, 320.0, 360.0)            # a 640 x 720 depth image, level camera at CAM_H


def depth_image(thing):
    """Floor, a wall 3 m away and, 1.5 m away, whatever `thing(x, height)` says is there
    (x: metres to the right, height: metres above the floor)."""
    v, u = np.mgrid[0:720, 0:640].astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        floor = np.where(v > K[3], CAM_H * K[1] / (v - K[3]), np.inf)
    depth = np.minimum(3.0, floor)
    x, height = (u - K[2]) * 1.5 / K[0], CAM_H - (v - K[3]) * 1.5 / K[1]
    mask = thing(x, height) & (height > 0)
    depth[mask] = 1.5
    us, vs = np.nonzero(mask)[1], np.nonzero(mask)[0]
    return depth, (us.min(), vs.min(), us.max() + 1, vs.max() + 1)


def measure_image(thing):
    depth, box = depth_image(thing)
    return G.measure_scene(G.points_in_box(depth, box, K, grow=0.2), MEASURED_FLOOR,
                           sample_area=G.box_sample_area(depth.shape, box, K, grow=0.2))


def test_a_solid_strip_in_front_of_the_ladder_gets_no_angle_and_no_base_height():
    """What a box around a half-hidden ladder holds: a strip of the big bag in front of it."""
    m = measure_image(lambda x, h: (abs(x) < 0.12) & (h < 1.0))
    assert m.valid and m.fill > G.SOLID_FILL
    assert m.angle_deg is None and m.base_height_m is None and not m.stands_on_slab
    assert any("without gaps" in n for n in m.notes)


def test_rails_and_rungs_are_mostly_gaps_and_are_measured():
    m = measure_image(lambda x, h: (h < 1.25) & (((abs(x) > 0.17) & (abs(x) < 0.23)) | ((abs(x) <= 0.17) & (h % 0.28 < 0.03))))
    assert m.valid and m.fill < 0.6
    assert m.angle_deg == pytest.approx(90.0, abs=3.0) and m.base_height_m == 0.0


def test_without_the_sampling_area_nothing_is_said_about_gaps():
    depth, box = depth_image(lambda x, h: (abs(x) < 0.12) & (h < 1.0))
    m = G.measure_scene(G.points_in_box(depth, box, K, grow=0.2), MEASURED_FLOOR)
    assert m.fill is None and m.angle_deg is not None


def test_something_nearer_in_the_widened_margin_is_not_measured_instead_of_the_ladder():
    """The detector's box is around the ladder. A big bag beside it, nearer to the camera,
    reaches into the margin by which the box is widened. Seen in simulation: the bag's edge was
    measured (84 deg) and the ladder at 68 deg was thrown away as background."""
    ladder = leaning_ladder(68.0)
    foot_y = 3.0 - 3.0 * math.cos(math.radians(68.0))
    bag_edge = plane_patch([0.30, foot_y - 0.6, 0.0], [0.14, 0, 0], [0, 0, 1.0], 6000, noise=0.006)     # a vertical strip
    floor = plane_patch([-0.8, 1.0, 0.0], [1.6, 0, 0], [0, 2.0, 0], 8000)
    wall = plane_patch([-0.8, 3.0, 0.0], [1.6, 0, 0], [0, 0, 2.6], 20000)
    pts = to_camera(np.vstack([ladder, bag_edge, floor, wall]))
    inside = np.abs(pts[:, 0]) < 0.27                                    # the box as drawn: around the ladder only
    fooled = measure(pts)
    assert fooled.angle_deg is None or fooled.angle_deg > 80.0           # without the box: the bag's edge
    m = measure(pts, core=inside)
    assert m.valid and m.angle_deg == pytest.approx(68.0, abs=2.5) and m.base_height_m == 0.0


def test_in_box_projects_points_to_pixels():
    k = (100.0, 100.0, 50.0, 50.0)
    pts = np.array([[0.0, 0.0, 2.0], [0.5, 0.0, 2.0], [0.0, -0.5, 1.0]])           # pixels (50, 50), (75, 50), (50, 0)
    assert G.in_box(pts, (40, 40, 60, 60), k).tolist() == [True, False, False]
    assert G.in_box(pts, (40, 0, 80, 60), k).tolist() == [True, True, True]


def test_when_nothing_in_the_box_can_be_measured_the_thing_beside_it_gives_a_position_only():
    """A far ladder that the depth camera does not resolve: the box is empty apart from wall and floor."""
    post = plane_patch([0.30, 1.9, 0.0], [0.14, 0, 0], [0, 0, 1.2], 6000, noise=0.006)
    floor = plane_patch([-0.8, 1.0, 0.0], [1.6, 0, 0], [0, 2.0, 0], 8000)
    wall = plane_patch([-0.8, 3.0, 0.0], [1.6, 0, 0], [0, 0, 2.6], 20000)
    pts = to_camera(np.vstack([post, floor, wall]))
    m = measure(pts, core=np.abs(pts[:, 0]) < 0.27)
    assert not m.valid and "beside" in m.why_invalid
    assert m.foot_xyz is not None and m.range_m == pytest.approx(1.9, abs=0.1)
    assert m.angle_deg is None and m.base_height_m is None
