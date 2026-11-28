"""Tests for the MuJoCo mock site. Skipped when the simulation extras are not installed."""
import csv
import json
import math
import os
import sys

import numpy as np
import pytest

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
mujoco = pytest.importorskip("mujoco")
cv2 = pytest.importorskip("cv2")

from sim import layout as L  # noqa: E402
from sim import nav, scene, textures  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.recorder import Recorder  # noqa: E402
from sim.robot import ROBOT_RADIUS, Pose2D, SimRobot  # noqa: E402
from sim.tour import PLAN_INFLATE, STANDOFFS, base_pose_for  # noqa: E402
from ssp.registration import distort_plumb_bob, register_depth  # noqa: E402


@pytest.fixture(scope="module")
def robot(tmp_path_factory):
    """Bag geometry without noise, blur or sway: for tests that check where things are."""
    r = SimRobot(build_dir=tmp_path_factory.mktemp("sim"), sensors=S.ideal(S.BAG))
    yield r
    r.close()


@pytest.fixture(scope="module")
def noisy(tmp_path_factory):
    r = SimRobot(build_dir=tmp_path_factory.mktemp("sim_noisy"), sensors=S.BAG)
    yield r
    r.close()


def _look_at(robot, ladder, distance):
    robot.set_pose(*base_pose_for(ladder, distance, robot.camera_offset))
    return robot.capture()


def _project(sensors, T_world, point):
    p = np.linalg.inv(T_world) @ np.append(point, 1.0)
    x, y = distort_plumb_bob(np.array([p[0] / p[2]]), np.array([p[1] / p[2]]), sensors.colour.distortion)
    return sensors.colour.fx * x[0] + sensors.colour.cx, sensors.colour.fy * y[0] + sensors.colour.cy, p[2]


def test_site_covers_every_state_from_the_brief():
    site = L.default_site()
    assert 6 <= len(site.ladders) <= 8
    assert len({l.aruco_id for l in site.ladders}) == len(site.ladders)
    truth = {r["ladder_id"]: r for r in site.ground_truth()}
    assert [i for i, r in truth.items() if r["sticker"]["overdue"]] == ["L2"]
    assert [i for i, r in truth.items() if r["sticker"]["grid_empty"]] == ["L5"]
    assert [i for i, r in truth.items() if r["sticker"]["dirty"]] == ["L6"]
    assert [i for i, r in truth.items() if r["spreader_loose"]] == ["L7"]
    assert [i for i, r in truth.items() if r["base_height_m"] > 0] == ["L8"]
    angles = {i: r["angle_deg"] for i, r in truth.items() if r["angle_deg"] is not None}
    assert angles["L3"] > 75 and angles["L4"] < 65


def test_sensors_sit_where_the_bag_says(robot):
    s = robot.sensors
    robot.set_pose(*robot.site.start_pose)
    colour, depth = robot.data.cam_xpos[robot.cam_id], robot.data.cam_xpos[robot.depth_cam_id]
    lidar = robot.data.site_xpos[robot.lidar_site]
    assert colour[2] == pytest.approx(s.camera_height_m, abs=1e-3) and lidar[2] == pytest.approx(s.lidar_height_m, abs=1e-3)
    assert colour[0] - lidar[0] == pytest.approx(s.camera_ahead_of_lidar_m, abs=1e-3)
    # The robot faces +x here, so "left" is +y: the depth sensor is 59 mm to the left of the colour sensor.
    assert depth[1] - colour[1] == pytest.approx(0.0591, abs=5e-4)


def test_tags_sit_40_cm_above_the_feet_and_rails_have_the_stated_angle(robot):
    m, d = robot.model, robot.data
    for lad in robot.site.ladders:
        tag = d.geom_xpos[m.geom(f"{lad.ladder_id}/tag").id]
        assert tag[2] - lad.base_height_m == pytest.approx(L.TAG_HEIGHT, abs=0.002)
        assert math.hypot(tag[0] - lad.tag_xy()[0], tag[1] - lad.tag_xy()[1]) < 0.02
        if lad.ladder_type == L.LEANING:
            axis = d.geom_xmat[m.geom(f"{lad.ladder_id}/rail_l").id].reshape(3, 3)[:, 2]
            assert math.degrees(math.asin(axis[2])) == pytest.approx(lad.angle_deg, abs=1e-4)


def test_every_tag_is_decoded_and_lands_where_the_camera_model_says(robot):
    """The colour image follows the real camera matrix and lens distortion (OpenCV convention)."""
    det = cv2.aruco.ArucoDetector(textures.aruco_dictionary(), cv2.aruco.DetectorParameters())
    for lad in robot.site.ladders:
        frame = _look_at(robot, lad, 1.0)
        assert frame.rgb.shape == (720, 1280, 3) and frame.depth.shape == (480, 848)
        corners, ids, _ = det.detectMarkers(cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2GRAY))
        assert ids is not None and lad.aruco_id in ids.ravel(), lad.ladder_id
        seen = corners[list(ids.ravel()).index(lad.aruco_id)].reshape(4, 2).mean(0)
        u, v, _ = _project(robot.sensors, frame.colour_T_world, robot.data.geom_xpos[robot.model.geom(f"{lad.ladder_id}/tag").id])
        assert np.hypot(u - seen[0], v - seen[1]) < 1.5, lad.ladder_id


def test_depth_is_not_aligned_and_registration_recovers_the_colour_view(robot):
    """Depth comes from its own camera. After registration with the published extrinsic it must
    agree with the depth the colour camera itself would see."""
    s = robot.sensors
    frame = _look_at(robot, robot.site.ladder("L1"), 1.5)
    reg = register_depth(frame.depth, s.depth.k, s.colour.k, (s.colour.width, s.colour.height),
                         np.array(s.T_colour_depth), s.colour.distortion)
    truth = robot.true_depth_in_colour()
    both = (reg > 0) & (truth > 0)
    assert both.mean() > 0.5
    assert (np.abs(reg - truth)[both] < 0.02).mean() > 0.99
    # Without registration the two disagree wherever there is a depth edge: the images are different views.
    naive = cv2.resize(frame.depth, (s.colour.width, s.colour.height), interpolation=cv2.INTER_NEAREST)
    assert (np.abs(naive - truth)[(naive > 0) & (truth > 0)] < 0.02).mean() < 0.99


def test_depth_respects_the_minimum_range(robot):
    frame = _look_at(robot, robot.site.ladder("L1"), 0.3)
    valid = frame.depth[frame.depth > 0]
    assert valid.size and valid.min() >= robot.sensors.depth_min_m


def test_noisy_depth_has_the_stereo_shadow_and_noise(noisy):
    frame = _look_at(noisy, noisy.site.ladder("L1"), 1.5)
    assert not frame.depth[:, :10].any()                       # the left border has no depth
    assert 0.80 < (frame.depth > 0).mean() < 0.99
    wall = frame.depth[60:160, 500:800]                        # plain wall behind the ladder
    wall = wall[wall > 0]
    expected = noisy.sensors.depth_sigma_m(np.median(wall))
    assert 0.5 * expected < wall.std() < 2.0 * expected


def test_lidar_matches_the_helios_in_the_bag(robot):
    robot.set_pose(*robot.site.start_pose)
    scan = robot.lidar_scan()
    xyz = scan["xyz"].astype(np.float64)
    assert len(xyz) > 20000 and set(np.unique(scan["ring"])) == set(range(32))
    el = np.degrees(np.arcsin(xyz[:, 2] / np.linalg.norm(xyz, axis=1)))
    assert el.min() == pytest.approx(-52.75, abs=0.05) and el.max() == pytest.approx(14.86, abs=0.05)
    assert np.abs(np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))).max() <= 135.01      # rear sector empty
    assert 0.0 <= scan["t"].min() and scan["t"].max() < 0.1
    world = xyz @ scan["R_world_lidar"].T + scan["origin_world"]
    x0, y0, x1, y1 = robot.site.bounds
    assert world[:, 2].min() > -0.01 and world[:, 2].max() < L.WALL_H + 0.01
    assert (world[:, 0] > x0 - 0.01).all() and (world[:, 0] < x1 + 0.01).all()
    assert (world[:, 1] > y0 - 0.01).all() and (world[:, 1] < y1 + 0.01).all()


def test_a_scan_taken_while_turning_is_skewed(robot):
    robot.set_pose(*robot.site.start_pose)
    here = Pose2D(**vars(robot.pose))
    still = robot.lidar_scan()
    same = robot.lidar_scan(here, here)
    assert np.allclose(still["xyz"], same["xyz"], atol=1e-4)
    turning = robot.lidar_scan(here, Pose2D(here.x, here.y, here.yaw + 0.3))
    n = min(len(still["xyz"]), len(turning["xyz"]))
    assert len(still["xyz"]) != len(turning["xyz"]) or not np.allclose(still["xyz"][:n], turning["xyz"][:n], atol=0.05)


def test_robot_cannot_walk_through_things(robot):
    robot.set_pose(*robot.site.start_pose)
    for _ in range(100):
        robot.drive(-0.5, 0.0)                         # backwards into the west wall
    assert robot.pose.x > ROBOT_RADIUS - 0.01
    assert robot.collides(*robot.site.ladder("L5").xy)


def test_body_sways_only_while_moving(noisy):
    noisy.set_pose(*noisy.site.start_pose)
    level = noisy.capture().up_in_colour()
    tilts = []
    for _ in range(12):
        noisy.drive(0.5, 0.0)
        up = noisy.capture().up_in_colour()
        tilts.append(math.degrees(math.acos(min(1.0, abs(float(up @ level))))))
    assert 0.3 < max(tilts) < 3.0                      # gravity is not constant in the camera frame


def test_every_ladder_has_a_reachable_standoff_pose(robot):
    site = L.default_site()
    grid = nav.Grid(site, PLAN_INFLATE)
    assert PLAN_INFLATE > ROBOT_RADIUS
    for lad in site.ladders:
        paths = [grid.plan(site.start_pose[:2], base_pose_for(lad, d, robot.camera_offset)[:2]) for d in STANDOFFS]
        assert any(paths), lad.ladder_id


def test_the_old_sheet_values_are_one_switch_away(tmp_path, monkeypatch):
    monkeypatch.setenv("SSP_SIM_SENSORS", "sheet")
    assert S.active() is S.SHEET
    r = SimRobot(build_dir=tmp_path)
    frame = r.capture()
    assert frame.rgb.shape == (800, 1280, 3) and frame.depth.shape == (800, 1280)      # depth aligned to colour
    assert r.data.cam_xpos[r.cam_id][2] == pytest.approx(0.78, abs=1e-3)
    assert len(np.unique(r.lidar_scan()["ring"])) == 32
    r.close()
    monkeypatch.setenv("SSP_SIM_SENSORS", "nonsense")
    with pytest.raises(ValueError):
        S.active()


def test_runs_without_the_downloaded_b2_model(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "B2_XML", tmp_path / "missing.xml")
    r = SimRobot(build_dir=tmp_path, sensors=S.ideal(S.BAG))
    assert not r.info["is_b2_model"]
    assert r.data.cam_xpos[r.cam_id][2] == pytest.approx(r.sensors.camera_height_m, abs=1e-3)
    assert len(r.lidar_scan()["xyz"]) > 5000
    r.close()


def test_recorder_writes_the_layout_of_an_extracted_bag(noisy, tmp_path):
    noisy.set_pose(*noisy.site.start_pose)
    rec = Recorder(noisy, tmp_path)
    for k in range(6):
        noisy.drive(0.4, 0.3)
        rec.tick(camera=k % 2 == 1)
    rec.close()
    meta = json.loads((tmp_path / "meta.json").read_text())
    for key in ("colour", "depth", "depth_scale_m", "depth_aligned_to_colour", "T_colour_depth", "frames", "counts"):
        assert key in meta
    assert meta["counts"] == {"colour": 3, "depth": 3, "cloud": 6, "imu": 60} and meta["depth_aligned_to_colour"] is False
    frames = list(csv.DictReader(open(tmp_path / "frames.csv")))
    assert [f["colour"] for f in frames] == ["000000", "000001", "000002"] and frames[0]["cloud"] == "000001"
    depth = cv2.imread(str(tmp_path / "depth" / "000000.png"), cv2.IMREAD_UNCHANGED)
    assert depth.dtype == np.uint16 and depth.shape == (480, 848)
    cloud = np.load(tmp_path / "cloud" / "000003.npy")
    assert cloud.dtype.names == ("x", "y", "z", "intensity", "ring", "t")
    imu = list(csv.DictReader(open(tmp_path / "imu.csv")))
    q = np.array([[float(r[k]) for k in ("qx", "qy", "qz", "qw")] for r in imu])
    assert np.allclose(np.linalg.norm(q, axis=1), 1.0, atol=1e-5)
    assert np.mean([float(r["az"]) for r in imu]) == pytest.approx(9.81, abs=1.0)
    assert (tmp_path / "poses.csv").is_file() and (tmp_path / "truth" / "labels" / "000000.png").is_file()
    assert len(json.loads((tmp_path / "ground_truth.json").read_text())) == len(noisy.site.ladders)


# ------------------------------------------------------------------ the simulated IMU
def _imu_robot(tmp_path_factory, sensors):
    r = SimRobot(build_dir=tmp_path_factory.mktemp("sim_imu"), sensors=sensors)
    r.imu_since_last_call()
    return r


def _mount(sensors):
    from sim.robot import _rot_zyx
    roll, pitch, yaw = (math.radians(v) for v in sensors.imu_mount_rpy_deg)
    return _rot_zyx(yaw, pitch, roll)


def test_imu_rows_have_the_layout_and_rate_of_the_bags_imu_csv(tmp_path_factory):
    r = _imu_robot(tmp_path_factory, S.ideal(S.BAG))
    p = r.pose
    assert r.move_to(p.x, p.y, p.yaw + 0.05, 0.1, check=False)
    rows = np.array(r.imu_since_last_call())
    assert rows.shape == (10, 11)                                              # 100 Hz; stamp, q x y z w, w x y z, a x y z
    assert np.allclose(np.diff(rows[:, 0]), 0.01) and rows[-1, 0] == pytest.approx(r.time)
    assert np.allclose(np.linalg.norm(rows[:, 1:5], axis=1), 1.0)
    assert r.imu_since_last_call() == []                                       # no time has passed
    r.close()


def test_imu_at_rest_measures_gravity_in_its_own_tilted_frame_and_the_gyro_its_bias(tmp_path_factory):
    r = _imu_robot(tmp_path_factory, S.BAG)
    p = r.pose
    for _ in range(20):
        r.move_to(p.x, p.y, p.yaw, 0.1, check=False)
    rows = np.array(r.imu_since_last_call())
    up_in_imu = _mount(S.BAG).T @ np.array([0.0, 0.0, 1.0])                    # the body is level: only the mounting tilts it
    assert rows[:, 8:11].mean(axis=0) == pytest.approx(9.81 * up_in_imu, abs=0.01)
    assert abs(up_in_imu[2]) < 0.9995                                          # the made-up mounting is really tilted
    assert np.degrees(rows[:, 5:8].mean(axis=0)) == pytest.approx(S.BAG.imu_gyro_bias_dps, abs=0.08)
    assert np.degrees(rows[:, 5:8].std(axis=0)) == pytest.approx(S.BAG.imu_gyro_sigma_dps, rel=0.35)
    r.close()


@pytest.mark.parametrize("with_orientation", [True, False])
def test_the_turn_about_the_vertical_is_recovered_without_knowing_the_mounting(tmp_path_factory, with_orientation):
    from ssp.imu import ImuTrack
    r = _imu_robot(tmp_path_factory, S.ideal(S.BAG))                           # no noise, but the made-up mounting
    p = r.pose
    rows = []
    for k in range(1, 31):                                                     # 3 s at 0.4 rad/s, standing on the spot
        r.move_to(p.x, p.y, p.yaw + 0.04 * k, 0.1, check=False)
        rows += r.imu_since_last_call()
    rows = np.array(rows)
    assert np.abs(rows[:, 5:7]).max() > 0.01                                   # the rate is NOT only on the IMU's z axis
    if not with_orientation:
        rows[:, 1:5] = 0.0
    imu = ImuTrack(rows)
    assert imu.yaw_change(rows[0, 0], rows[-1, 0]) == pytest.approx(0.4 * (rows[-1, 0] - rows[0, 0]), rel=0.01)
    r.close()


def test_the_accelerometer_feels_the_robot_speeding_up(tmp_path_factory):
    r = _imu_robot(tmp_path_factory, S.ideal(S.BAG))
    p = r.pose
    r.move_to(p.x + 0.05, p.y, p.yaw, 0.1, check=False)                        # from rest to 0.5 m/s within 0.1 s
    speeding_up = np.array(r.imu_since_last_call())[:, 8:11]
    r.move_to(p.x + 0.10, p.y, p.yaw, 0.1, check=False)                        # the same speed again
    steady = np.array(r.imu_since_last_call())[:, 8:11]
    in_body = lambda a: (_mount(S.BAG) @ a.T).T                                # IMU frame -> body frame
    start = r.site.start_pose
    ahead = np.array([math.cos(start[2]), math.sin(start[2]), 0.0])            # the drive was along world x; the body's x if it faces that way
    felt = in_body(speeding_up).mean(axis=0)
    assert felt[2] == pytest.approx(9.81, abs=0.05)
    assert math.hypot(felt[0], felt[1]) == pytest.approx(5.0, abs=0.1)         # 0.5 m/s gained in 0.1 s
    assert felt[:2] @ ahead[:2] == pytest.approx(5.0 * math.cos(start[2]), abs=0.1)     # ... along the direction of travel (world x), seen from the body
    assert math.hypot(*in_body(steady).mean(axis=0)[:2]) < 0.05
    r.close()


def test_the_scene_is_the_same_in_every_process():
    """The waste pile's boxes were placed with a generator seeded by hash(name), and Python salts
    the hash of a string anew in every process: the mapping drive and the patrol saw two different
    piles, and two runs of the same patrol drifted apart (found with the viewer comparison of step 9)."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    code = ("import hashlib; from sim import fixtures, generate; "
            "print(hashlib.md5(''.join(fixtures.fixture_xml(f) for n in ('default', 's2') "
            "for f in generate.get_site(n).fixtures).encode()).hexdigest())")
    root = Path(__file__).resolve().parent.parent
    seen = {subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, check=True,
                           env={**os.environ, "PYTHONHASHSEED": seed}).stdout.strip() for seed in ("1", "2", "3")}
    assert len(seen) == 1 and len(next(iter(seen))) == 32
