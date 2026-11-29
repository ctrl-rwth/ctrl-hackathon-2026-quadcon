"""Scan-to-map localisation against a fixed map, on a synthetic room. No simulator involved."""
import math

import numpy as np
import pytest

pytest.importorskip("kiss_icp")

from ssp import localize as Z  # noqa: E402
from ssp import mapping  # noqa: E402
from ssp import motion as M  # noqa: E402
from ssp.imu import ImuTrack  # noqa: E402

from .synthetic import LIDAR_Z, PERIOD, imu_rows, patch, room, skewed_scan, turning_drive, write_run  # noqa: E402

T0 = 100.0


def at(x, y, yaw):
    return M.pose_from_2d(x, y, yaw, LIDAR_Z)


def scans_along(path, rng, world=None):
    """(xyz, time of each point, pose at the end) for a drive along `path`, one pose per PERIOD."""
    world = room() if world is None else world
    for k, (a, b) in enumerate(zip(path, path[1:])):
        xyz, s = skewed_scan(world, a, b, rng)
        yield xyz, T0 + (k + s) * PERIOD, at(*b)


def standing(x, y, yaw, n=1):
    return [(x, y, yaw)] * (n + 1)


@pytest.fixture(scope="module")
def matcher():
    return Z.ScanMatcher(room())


def test_a_scan_is_placed_from_a_guess_that_is_off(matcher):
    rng = np.random.default_rng(1)
    xyz, _, truth = next(scans_along(standing(4.0, 2.5, 0.6), rng))
    match = matcher.locate(xyz, at(4.15, 2.4, 0.6 + math.radians(6)))
    metres, degrees = M.pose_difference(truth, match.pose)
    assert metres < 0.02 and degrees < 0.5
    assert match.inlier_share > 0.9 and match.mean_residual_m < 0.04 and match.fit_m < 0.04
    rough = matcher.locate(xyz, at(4.15, 2.4, 0.6), quality=False)
    assert rough.inlier_share == 0.0 and math.isnan(rough.mean_residual_m)      # not measured, on request


def test_the_map_is_never_changed(matcher):
    before = matcher.points.copy()
    rng = np.random.default_rng(2)
    stranger = patch([20, 20, 0], [3, 0, 0], [0, 0, 2])                         # something the map does not contain
    loc = Z.Localizer(matcher, at(3.0, 3.0, 0.0))
    for xyz, t, _ in scans_along([(3.0 + 0.05 * k, 3.0, 0.1 * k) for k in range(8)], rng, np.vstack([room(), stranger])):
        loc.update(xyz, t)
    assert loc.valid_count == 7
    assert np.array_equal(before, matcher.points)
    assert np.array_equal(before, np.asarray(matcher._map.point_cloud()).astype(np.float32))


def test_limits_name_what_is_wrong():
    lim = Z.Limits()
    good = Z.Match(np.eye(4), 0.95, 0.02, 900)
    why = lambda m=good, jump=(0.03, 1.0), searching=False, imu=True, usual=None: lim.why_bad(m, *jump, searching, imu, usual)
    assert why() == ""
    assert "scan points" in why(Z.Match(np.eye(4), 0.95, 0.02, 20))
    assert "off on average" in why(Z.Match(np.eye(4), 0.95, 0.08, 900)) and "off on average" in why(Z.Match(np.eye(4), 0.95, float("nan"), 900))
    assert "more than the robot can have moved" in why(jump=(0.3, 1.0)) and "more than the robot" in why(jump=(0.03, 8.0))
    assert why(jump=(0.03, 8.0), imu=False) == ""                               # without the IMU the guess may be that far off
    assert why(jump=(0.4, 15.0), searching=True) == "" and "more than the robot" in why(jump=(0.8, 5.0), searching=True)


def test_after_missed_scans_the_robot_may_have_moved_further():
    """Replay of tour3, 29 Nov: one gap of 1.0 s, the fix 0.22 m from the guess, refused, lost for good."""
    lim = Z.Limits()
    good = Z.Match(np.eye(4), 0.95, 0.02, 900)
    assert "more than the robot" in lim.why_bad(good, 0.22, 1.0, False, True, None, gap_s=0.1)      # the next scan: as before
    assert lim.why_bad(good, 0.22, 1.0, False, True, None, gap_s=1.0) == ""                         # a second later
    assert "more than the robot" in lim.why_bad(good, 1.3, 1.0, False, True, None, gap_s=1.0)       # 0.2 + 0.9 m at most
    assert lim.why_bad(good, 0.6, 5.0, True, True, None, gap_s=1.0) == ""                           # searching: 0.5 + 0.9 m
    assert "more than the robot" in lim.why_bad(good, 0.6, 5.0, True, True, None)                   # no believed fix yet: the fixed 0.5 m
    assert "more than the robot" in lim.why_bad(good, 0.22, 8.0, False, True, None, gap_s=1.0)      # the turn comes from the IMU: no allowance
    assert "matches the map" in lim.why_bad(Z.Match(np.eye(4), 0.5, 0.02, 900), 0.1, 1.0, True, True, None, gap_s=30.0)   # time never excuses a bad fit


def test_the_inlier_test_is_relative_to_what_is_usual_in_the_place():
    lim = Z.Limits()
    share = lambda v, usual: lim.why_bad(Z.Match(np.eye(4), v, 0.02, 900), 0.0, 0.0, False, True, usual)
    assert share(0.80, None) == "" and "matches the map" in share(0.55, None)   # nothing usual yet: only the floor
    assert "85 % needed here" in share(0.80, 1.00)                              # the simulated site: 0.80 is a drop
    assert share(0.78, 0.89) == ""                                              # the organisers' hall: 0.78 is normal
    assert "matches the map" in share(0.70, 0.89)
    assert "60 % needed here" in share(0.55, 0.65)                              # never below the floor


def test_a_drive_with_turns_is_followed_with_the_imu_and_worse_without(matcher):
    path = turning_drive()
    truth_yaw = [p[2] for p in path[1:]]

    def run(imu):
        loc = Z.Localizer(matcher, at(*path[0]), imu)
        errors, fixes = [], []
        for (xyz, t, truth), yaw in zip(scans_along(path, np.random.default_rng(3)), truth_yaw):
            f = loc.update(xyz, t)
            fixes.append(f)
            assert f.valid, f.why
            assert M.pose_difference(truth, f.pose)[0] < 0.05 and f.stamp == pytest.approx(t.max())
            errors.append(abs(math.degrees(M.wrap(f.yaw - yaw))))
        return errors, fixes

    with_imu, fixes = run(ImuTrack(imu_rows(path, T0)))
    assert max(with_imu) < 0.5
    assert fixes[0].searching and not fixes[1].searching and {f.rotation_from for f in fixes} == {"imu"}
    assert all(f.runtime_ms > 0 and f.age_s == 0 for f in fixes)
    assert (fixes[5].x, fixes[5].y) == pytest.approx(path[6][:2], abs=0.05)
    without, fixes = run(None)
    assert {f.rotation_from for f in fixes} == {"last motion"}
    assert max(without) > 2 * max(with_imu)                                     # where a turn starts, stops or reverses


def test_an_invalid_fix_keeps_the_last_valid_pose_and_says_how_old_it_is(matcher):
    rng = np.random.default_rng(4)
    path = standing(4.0, 3.0, 0.0, n=2) + [(4.0 + 0.05 * k, 3.0, 0.07 * k) for k in range(1, 6)]
    scans = list(scans_along(path, rng))
    loc = Z.Localizer(matcher, at(4.0, 3.0, 0.0), ImuTrack(imu_rows(path, T0)))
    for xyz, t, _ in scans[:2]:
        assert loc.update(xyz, t).valid
    before = loc.pose.copy()
    for k in (2, 3, 4):                                                         # the robot moves on, the scans are junk
        junk = rng.uniform(-6, 6, (4000, 3))
        f = loc.update(junk, scans[k][1][:4000])
        assert not f.valid and "matches the map" in f.why
        assert np.array_equal(f.pose, before) and np.array_equal(loc.pose, before)       # nothing is extrapolated
        assert f.age_s == pytest.approx((k - 1) * PERIOD, abs=0.01)
    xyz, t, truth = scans[5]                                                    # a real scan again: found by searching
    f = loc.update(xyz, t)
    assert f.valid and f.searching and f.age_s == 0 and loc.invalid_count == 3
    metres, degrees = M.pose_difference(truth, f.pose)
    assert metres < 0.04 and degrees < 0.6
    xyz, t, truth = scans[6]
    assert not loc.update(xyz, t).searching


def test_before_any_valid_fix_the_age_is_infinite(matcher):
    loc = Z.Localizer(matcher, at(4.0, 3.0, 0.0))
    f = loc.update(np.random.default_rng(5).uniform(-6, 6, (4000, 3)), np.full(4000, T0))
    assert not f.valid and f.age_s == float("inf") and np.allclose(f.pose, at(4.0, 3.0, 0.0))
    empty = loc.update(np.zeros((0, 3)), np.zeros(0))
    assert not empty.valid and "scan points" in empty.why


@pytest.mark.parametrize("dx, dy, dyaw", [(0.2, 0.0, 10), (0.0, -0.2, -10), (-0.14, 0.14, 10), (0.14, -0.14, -10), (0.4, 0.0, 15)])
def test_a_wrong_start_pose_is_corrected(matcher, dx, dy, dyaw):
    xyz, t, truth = next(scans_along(standing(4.0, 3.0, 0.0), np.random.default_rng(6)))
    loc = Z.Localizer(matcher, at(4.0 + dx, 3.0 + dy, math.radians(dyaw)))
    f = loc.update(xyz, t)
    assert f.valid and f.searching, f.why
    metres, degrees = M.pose_difference(truth, f.pose)
    assert metres < 0.03 and degrees < 0.5
    assert f.jump_m == pytest.approx(math.hypot(dx, dy), abs=0.04) and f.jump_deg == pytest.approx(abs(dyaw), abs=0.7)


def test_a_start_pose_that_is_far_off_is_refused_not_guessed(matcher):
    xyz, t, _ = next(scans_along(standing(4.0, 3.0, 0.0), np.random.default_rng(7)))
    for dx, dyaw in ((1.5, 0), (0.0, 60), (1.0, 40)):
        loc = Z.Localizer(matcher, at(4.0 + dx, 3.0, math.radians(dyaw)))
        f = loc.update(xyz, t)
        assert not f.valid and f.why


def test_poses_from_a_file_and_points_that_are_not_numbers_do_not_crash_it(matcher):
    """Seven decimals are not a rotation matrix any more, and the C++ below aborts the process on one."""
    rounded = np.round(at(4.0, 3.0, 0.3) @ M.pose_from_2d(0, 0, 0) @ np.block([[M.rotation_from_vector([0.01, -0.02, 0.0]), np.zeros((3, 1))], [np.zeros((1, 3)), 1]]), 7)
    assert not np.allclose(rounded[:3, :3] @ rounded[:3, :3].T, np.eye(3), atol=1e-12)
    assert np.allclose(M.proper_pose(rounded)[:3, :3] @ M.proper_pose(rounded)[:3, :3].T, np.eye(3), atol=1e-12)
    xyz, t, truth = next(scans_along(standing(4.0, 3.0, 0.3), np.random.default_rng(8)))
    xyz[::50] = np.nan                                                          # "no return"
    f = Z.Localizer(matcher, rounded).update(xyz, t)
    assert f.valid and M.pose_difference(truth, f.pose)[0] < 0.03
    with pytest.raises(ValueError):
        M.proper_pose(np.full((4, 4), np.nan))
    with pytest.raises(ValueError):
        Z.Localizer(matcher, np.eye(3))


def test_a_second_drive_is_localised_in_the_map_of_the_first(tmp_path):
    """Mapping and localisation together: the map of one drive, another drive along the same path."""
    path = turning_drive()
    built = mapping.build(mapping.Run.load(write_run(tmp_path / "teach", room(), path, np.random.default_rng(9), t0=T0)))
    second = mapping.Run.load(write_run(tmp_path / "again", room(), path, np.random.default_rng(10), t0=T0))
    loc = Z.Localizer.from_map(built, imu=second.imu)
    x0, y0, a0 = path[0]
    worst = 0.0
    for scan, (x, y, a) in zip(second.scans(), path[1:]):
        f = loc.update(scan.xyz, scan.t)
        assert f.valid, f.why
        c, s = math.cos(a0), math.sin(a0)
        in_map = (c * (x - x0) + s * (y - y0), -s * (x - x0) + c * (y - y0))     # the map starts where the drive started
        worst = max(worst, math.hypot(f.x - in_map[0], f.y - in_map[1]))
    assert worst < 0.04 and loc.invalid_count == 0
    assert Z.Localizer.pose_on_floor(1.0, 2.0, 0.5, 0.72)[:3, 3] == pytest.approx([1.0, 2.0, 0.72])


def test_the_start_pose_is_given_as_words_or_as_numbers():
    """config/nav.yaml, `localisation.start_pose`, or a command line."""
    from ssp import gridmap
    poses = np.array([at(0.0, 0.0, 0.0), at(2.0, 1.0, 0.5)])
    built = mapping.Map(np.zeros((0, 3), np.float32), gridmap.GridMap((0.0, 0.0), np.zeros((1, 1), np.uint8)), poses[0], LIDAR_Z,
                        np.array([0.0, 1.0]), poses)
    assert np.allclose(Z.start_pose("map-start", built), poses[0]) and np.allclose(Z.start_pose(["map-end"], built), poses[1])
    given = Z.start_pose([1.0, 2.0, 90], built)
    assert M.pose_to_2d(given) == pytest.approx((1.0, 2.0, math.pi / 2)) and given[2, 3] == pytest.approx(LIDAR_Z)
    assert np.allclose(Z.start_pose(("1.0", "2.0", "90"), built), given)        # from a command line: strings
    for bad in ("somewhere", [1.0, 2.0], None):
        with pytest.raises(ValueError):
            Z.start_pose(bad, built)
