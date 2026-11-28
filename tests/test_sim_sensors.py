"""The image-space sensor effects, on synthetic arrays (no MuJoCo needed)."""
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from sim import sensors as S  # noqa: E402


def test_bag_preset_reproduces_the_measured_field_of_view():
    c = S.BAG.colour
    assert 2 * np.degrees(np.arctan(c.width / 2 / c.fx)) == pytest.approx(89.7, abs=0.1)
    assert 2 * np.degrees(np.arctan(c.height / 2 / c.fy)) == pytest.approx(58.5, abs=0.1)
    assert len(S.BAG.lidar_elevations_deg) == 32 and S.BAG.lidar_elevations_deg[22] == 0.0
    T = np.array(S.BAG.T_colour_depth)
    assert np.allclose(T[:3, :3] @ T[:3, :3].T, np.eye(3), atol=1e-4) and T[0, 3] == pytest.approx(-0.0591, abs=1e-4)


def test_depth_noise_follows_the_stereo_law():
    rng = np.random.default_rng(0)
    for z in (1.0, 2.0, 3.0):
        noisy = S.depth_noise(np.full((240, 320), z, np.float32), S.BAG, rng)
        expected = z * z * 0.3 / (431.05 * 0.095)
        assert noisy.std() == pytest.approx(expected, rel=0.1)
    # 2 m and 3 m on the bag's floor were 24 mm and 74 mm along the optical axis.
    assert S.BAG.depth_sigma_m(2.0) == pytest.approx(0.029, abs=0.006)
    assert not S.depth_noise(np.zeros((10, 10), np.float32), S.BAG, rng).any()      # no depth stays no depth


def test_fattening_widens_a_rail_and_closes_a_narrow_gap():
    d = np.full((60, 100), 4.0, np.float32)
    d[:, 40:44] = 1.5                                        # a rail 4 px wide
    d[:, 50:52] = 0.0                                        # a hole
    fat = S.fatten_foreground(d, 2)
    assert (fat[30] == 1.5).sum() == 8                       # 2 px wider on each side
    assert (fat[30, 50:52] == 4.0).all()                     # the hole takes the surrounding depth
    assert S.fatten_foreground(d, 0) is d


def _post_scene(width_px: int):
    """A post 1 m away, `width_px` wide from column 200, in front of a wall 4 m away: the left
    imager's depth image and what the right imager sees (everything shifted left by fx b / z)."""
    fx, b = 431.05, 0.095
    left = np.full((40, 400), 4.0, np.float32)
    left[:, 200:200 + width_px] = 1.0
    shift_post = fx * b / 1.0
    right = np.full_like(left, 4.0)
    right[:, int(round(200 - shift_post)):int(round(200 + width_px - shift_post))] = 1.0
    return left, right, fx, b, shift_post - fx * b / 4.0, int(fx * b / 4.0)


def test_stereo_shadow_hides_the_strip_the_second_imager_cannot_see():
    """Wide object: the wall directly left of it is hidden from the second imager over a strip as
    wide as the difference of the two disparities (30.7 px here)."""
    left, right, fx, b, disparity_gap, border = _post_scene(60)
    out = S.stereo_shadow(left, right, fx, b)
    assert (out[20, 200:260] == 1.0).all()                   # the post itself keeps its depth
    hidden = np.nonzero(out[20] == 0)[0]
    shadow = hidden[hidden > border + 1]
    assert shadow.max() == 199 and len(shadow) == pytest.approx(disparity_gap, abs=2)
    assert (out[20, :border] == 0).all()                     # and the left border, which the second imager never sees


def test_stereo_shadow_of_a_thin_rail_is_as_wide_as_the_rail():
    """Thin object (narrower than the disparity difference): the shadow is as wide as the object
    and detached from it, which is the dark band left of each ladder rail in the real images."""
    left, right, fx, b, disparity_gap, border = _post_scene(12)
    out = S.stereo_shadow(left, right, fx, b)
    hidden = np.nonzero(out[20] == 0)[0]
    shadow = hidden[hidden > border + 1]
    assert len(shadow) == pytest.approx(12, abs=2)
    assert shadow.max() < 200 - 10 and shadow.min() == pytest.approx(200 - disparity_gap, abs=2)


def test_finish_depth_applies_the_range_limits():
    rng = np.random.default_rng(1)
    d = np.concatenate([np.full((20, 100), 0.3, np.float32), np.full((20, 100), 2.0, np.float32),
                        np.full((20, 100), 30.0, np.float32)])
    out = S.finish_depth(d, None, S.ideal(S.BAG), rng)
    assert not out[:20].any() and not out[40:].any() and (out[20:40] == 2.0).all()


def test_motion_blur_smears_only_along_the_motion():
    img = np.zeros((41, 41, 3), np.uint8)
    img[20, 20] = 255
    out = S.motion_blur(img, 10.0, 0.0)
    assert (out[20, :, 0] > 0).sum() >= 9 and not out[10].any() and not out[30].any()
    assert S.motion_blur(img, 0.5, 0.0) is img


def test_lens_distortion_maps_leave_the_centre_alone():
    maps = S.distortion_maps(S.BAG.colour, 24)
    c = S.BAG.colour
    u, v = int(round(c.cx)), int(round(c.cy))
    assert maps[0][v, u] == pytest.approx(u + 24, abs=0.6) and maps[1][v, u] == pytest.approx(v + 24, abs=0.6)
    assert 0 < maps[0].min() and maps[0].max() < c.width + 48 - 1          # the padded render covers every ray
    assert 0 < maps[1].min() and maps[1].max() < c.height + 48 - 1
    assert abs(maps[0][0, 0] - 24) > 1.0                                    # and the corner does move
    assert S.distortion_maps(S.SHEET.colour, 0) is None


def test_lidar_rays_follow_the_firing_order_seen_in_the_bag():
    rays = S.lidar_rays(S.BAG)
    az = np.degrees(np.arctan2(rays["direction"][:, 1], rays["direction"][:, 0]))
    assert az[0] == pytest.approx(-3.6, abs=0.01) and az[32] == pytest.approx(-3.8, abs=0.01)   # clockwise
    assert np.abs(az).max() <= 135.0 + 1e-6
    assert (np.diff(rays["t"]) >= 0).all() and rays["t"][-1] < 0.1
    assert len(rays["t"]) == 32 * 1351                       # 270 deg of 360 at 0.2 deg, both ends included
