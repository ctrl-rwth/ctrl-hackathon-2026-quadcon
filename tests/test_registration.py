"""Depth-to-colour registration on synthetic scenes with a known answer."""
import numpy as np
import pytest

from ssp.registration import depth_edges, distort_plumb_bob, register_depth

DEPTH_K = (431.05, 431.05, 425.93, 241.04)      # 848 x 480, values of the robot's D457
COLOUR_K = (643.64, 642.90, 643.50, 361.96)     # 1280 x 720
SIZE = (1280, 720)


def shift(tx=-0.0591, ty=0.0, tz=0.0):
    T = np.eye(4)
    T[:3, 3] = (tx, ty, tz)
    return T


def test_a_plane_keeps_its_depth_and_fills_the_colour_image():
    depth = np.full((480, 848), 2.0, np.float32)
    reg = register_depth(depth, DEPTH_K, COLOUR_K, SIZE, shift())
    inner = reg[60:660, 100:1180]
    assert (inner > 0).mean() == 1.0                        # no grid of holes
    assert np.allclose(inner, 2.0, atol=1e-5)


def test_depth_changes_by_the_offset_along_the_optical_axis():
    depth = np.full((480, 848), 2.0, np.float32)
    reg = register_depth(depth, DEPTH_K, COLOUR_K, SIZE, shift(tz=0.10))
    assert np.allclose(reg[200:500, 300:900], 2.10, atol=1e-5)


@pytest.mark.parametrize("z", [1.0, 2.0, 3.0])
def test_a_point_lands_where_the_pinhole_model_says(z):
    """One block of depth pixels at range z; everything else invalid. The block must appear at
    u' = fx_c (X - 0.0591) / z + cx_c, i.e. shifted left by fx_c * 0.0591 / z pixels."""
    depth = np.zeros((480, 848), np.float32)
    depth[236:246, 421:431] = z                            # centred on the depth principal point
    reg = register_depth(depth, DEPTH_K, COLOUR_K, SIZE, shift())
    v, u = np.nonzero(reg)
    X = (425.5 - DEPTH_K[2]) * z / DEPTH_K[0]              # centre of the block, depth frame
    Y = (240.5 - DEPTH_K[3]) * z / DEPTH_K[1]
    expect_u = COLOUR_K[0] * (X - 0.0591) / z + COLOUR_K[2]
    expect_v = COLOUR_K[1] * Y / z + COLOUR_K[3]
    assert abs(u.mean() - expect_u) < 1.0 and abs(v.mean() - expect_v) < 1.0
    assert expect_u < COLOUR_K[2] - 0.9 * COLOUR_K[0] * 0.0591 / z      # it really moved left


def test_the_nearest_surface_wins():
    depth = np.full((480, 848), 4.0, np.float32)           # far wall
    depth[200:280, 400:420] = 1.0                           # a rail in front of it
    reg = register_depth(depth, DEPTH_K, COLOUR_K, SIZE, shift())
    # The rail moves left by 643.64 * 0.0591 / 1.0 = 38 px, the wall by 9.5 px: where the rail
    # lands it must hide the wall, and nothing may be nearer than the rail.
    u_rail = int(COLOUR_K[0] * ((410 - DEPTH_K[2]) * 1.0 / DEPTH_K[0] - 0.0591) / 1.0 + COLOUR_K[2])
    v_rail = int(COLOUR_K[1] * ((240 - DEPTH_K[3]) / DEPTH_K[1]) + COLOUR_K[3])
    assert reg[v_rail, u_rail] == pytest.approx(1.0)
    assert reg[reg > 0].min() == pytest.approx(1.0)
    assert reg[v_rail, u_rail + 120] == pytest.approx(4.0)


def test_invalid_depth_stays_invalid_and_points_behind_the_camera_are_dropped():
    assert not register_depth(np.zeros((480, 848), np.float32), DEPTH_K, COLOUR_K, SIZE, shift()).any()
    depth = np.full((480, 848), 0.3, np.float32)
    assert not register_depth(depth, DEPTH_K, COLOUR_K, SIZE, shift(tz=-0.5)).any()


def test_distortion_is_identity_at_the_centre_and_small_at_the_corner():
    d = [-0.05437, 0.06552, -0.00077, 0.00008, -0.02152]
    x, y = distort_plumb_bob(np.array([0.0, 0.99]), np.array([0.0, 0.56]), d)
    assert x[0] == 0 and y[0] == 0
    assert 0 < abs(x[1] - 0.99) * 643.64 < 8                # a few pixels at the image corner


def test_depth_edges_marks_the_jump_and_nothing_else():
    depth = np.full((100, 100), 3.0, np.float32)
    depth[:, 50:] = 1.0
    e = depth_edges(depth)
    assert e[:, 50].all() and e.sum() == 100
    assert not depth_edges(np.full((50, 50), 2.0, np.float32)).any()
