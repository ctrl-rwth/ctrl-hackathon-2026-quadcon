"""Geometry: leaning angle and base height from points. (The decision rules are tested in the
Java protocol, protocol/src/test; the bridge to it in tests/test_java_protocol.py.)"""
import numpy as np
import pytest

from ssp import geometry as G


# ---------------------------------------------------------------- geometry
def synthetic_ladder(angle_deg, length=2.5, width=0.4, n=600, noise=0.01, seed=1):
    """Two rails leaning in the y-z plane (z up, y towards the wall), plus wall points behind."""
    rng = np.random.default_rng(seed)
    a = np.radians(angle_deg)
    s = rng.uniform(0, length, n)
    x = rng.choice([-width / 2, width / 2], n) + rng.normal(0, 0.01, n)
    pts = np.column_stack((x, s * np.cos(a), s * np.sin(a))) + rng.normal(0, noise, (n, 3))
    wall = np.column_stack((rng.uniform(-1, 1, 150), np.full(150, length * np.cos(a) + 0.3), rng.uniform(0, 2.5, 150)))
    return np.vstack((pts, wall))


@pytest.mark.parametrize("angle", [55, 65, 70, 75, 82])
def test_angle_recovered_within_one_degree(angle):
    g = G.measure_ladder(synthetic_ladder(angle), np.array([0, 0, 1.0]))
    assert g.valid, g.why_invalid
    assert abs(g.angle_deg - angle) < 1.0


def test_angle_is_frame_independent():
    pts = synthetic_ladder(70)
    th = np.radians(25)
    R = np.array([[1, 0, 0], [0, np.cos(th), -np.sin(th)], [0, np.sin(th), np.cos(th)]])   # tilted sensor
    g = G.measure_ladder(pts @ R.T, R @ np.array([0, 0, 1.0]))
    assert abs(g.angle_deg - 70) < 1.0


def test_short_visible_piece_is_rejected():
    g = G.measure_ladder(synthetic_ladder(70, length=0.45, n=300), np.array([0, 0, 1.0]))
    assert not g.valid


def test_wrong_gravity_shifts_angle_one_to_one():
    pts = synthetic_ladder(70)
    th = np.radians(3)                       # 3 degrees gravity error in the lean plane
    g_bad = np.array([0, np.sin(th), np.cos(th)])
    assert abs(abs(G.measure_ladder(pts, g_bad).angle_deg - 70) - 3) < 1.0


def test_backproject_and_base_height():
    depth = np.full((480, 640), 2.0); mask = np.zeros((480, 640), bool); mask[240, 320] = mask[240, 420] = True
    p = G.backproject(depth, mask, 400, 400, 320, 240)
    assert np.allclose(p[0], [0, 0, 2]) and np.allclose(p[1], [0.5, 0, 2])
    rng = np.random.default_rng(0)
    floor = np.column_stack((rng.uniform(-2, 2, 500), rng.uniform(0, 4, 500), rng.normal(0, 0.005, 500)))
    n, d, _ = G.fit_plane_ransac(floor)
    feet = np.column_stack((rng.uniform(-0.2, 0.2, 80), rng.uniform(1, 1.1, 80), rng.uniform(0.14, 0.30, 80)))
    h = G.height_above_plane(feet, n, d, up=np.array([0, 0, 1.0]))
    assert 0.12 < h < 0.17
