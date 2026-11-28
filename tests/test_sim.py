"""Tests for the MuJoCo mock site. Skipped when the simulation extras are not installed."""
import math
import os

import numpy as np
import pytest

os.environ.setdefault("MUJOCO_GL", "egl")
mujoco = pytest.importorskip("mujoco")
cv2 = pytest.importorskip("cv2")

from sim import layout as L  # noqa: E402
from sim import nav, scene, textures  # noqa: E402
from sim.robot import ROBOT_RADIUS, SimRobot  # noqa: E402
from sim.tour import PLAN_INFLATE, STANDOFFS, base_pose_for  # noqa: E402


@pytest.fixture(scope="module")
def robot(tmp_path_factory):
    r = SimRobot(build_dir=tmp_path_factory.mktemp("sim"))
    yield r
    r.close()


def _look_at(robot, ladder, distance):
    robot.set_pose(*base_pose_for(ladder, distance))
    return robot.capture()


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


def test_sensor_heights_match_the_measurements(robot):
    robot.set_pose(*robot.site.start_pose)
    assert robot.data.cam_xpos[robot.cam_id][2] == pytest.approx(scene.CAMERA_HEIGHT, abs=1e-3)
    lidar = robot.data.site_xpos[robot.model.site(scene.ROBOT_PREFIX + "lidar").id]
    assert lidar[2] == pytest.approx(scene.LIDAR_HEIGHT, abs=1e-3)
    assert robot.data.cam_xpos[robot.cam_id][0] - lidar[0] == pytest.approx(scene.CAMERA_AHEAD_OF_LIDAR, abs=1e-3)


def test_tags_sit_40_cm_above_the_feet_and_rails_have_the_stated_angle(robot):
    m, d = robot.model, robot.data
    for lad in robot.site.ladders:
        tag = d.geom_xpos[m.geom(f"{lad.ladder_id}/tag").id]
        # The sticker's centre is 1.5 mm proud of the rail face, which is tilted: allow 2 mm.
        assert tag[2] - lad.base_height_m == pytest.approx(L.TAG_HEIGHT, abs=0.002)
        assert math.hypot(tag[0] - lad.tag_xy()[0], tag[1] - lad.tag_xy()[1]) < 0.02
        if lad.ladder_type == L.LEANING:
            axis = d.geom_xmat[m.geom(f"{lad.ladder_id}/rail_l").id].reshape(3, 3)[:, 2]
            assert math.degrees(math.asin(axis[2])) == pytest.approx(lad.angle_deg, abs=1e-4)


def test_every_tag_is_decoded_and_lands_where_the_camera_model_says(robot):
    det = cv2.aruco.ArucoDetector(textures.aruco_dictionary(), cv2.aruco.DetectorParameters())
    fx, fy, cx, cy = robot.intrinsics()
    for lad in robot.site.ladders:
        frame = _look_at(robot, lad, 1.0)
        corners, ids, _ = det.detectMarkers(cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2GRAY))
        assert ids is not None and lad.aruco_id in ids.ravel(), lad.ladder_id
        seen = corners[list(ids.ravel()).index(lad.aruco_id)].reshape(4, 2).mean(0)
        tag_world = robot.data.geom_xpos[robot.model.geom(f"{lad.ladder_id}/tag").id]
        p = np.linalg.inv(frame.camera_T_world) @ np.append(tag_world, 1.0)
        u, v = fx * p[0] / p[2] + cx, fy * p[1] / p[2] + cy
        # OpenCV reports pixel centres, the pinhole model above uses pixel corners: 0.5 px offset.
        assert np.hypot(u - 0.5 - seen[0], v - 0.5 - seen[1]) < 1.5, lad.ladder_id
        # Depth is the distance along the optical axis, in metres.
        assert frame.depth[int(round(v)), int(round(u))] == pytest.approx(p[2], abs=0.03)


def test_depth_respects_the_d457_minimum_range(robot):
    lad = robot.site.ladder("L1")
    frame = _look_at(robot, lad, 0.3)
    valid = frame.depth[frame.depth > 0]
    assert valid.size and valid.min() >= 0.52


def test_lidar_points_lie_on_the_site(robot):
    robot.set_pose(*robot.site.start_pose)
    scan = robot.lidar_scan(noise_m=0.0)
    assert len(scan["xyz"]) > 5000 and set(np.unique(scan["ring"])) <= set(range(32))
    world = scan["xyz"] @ scan["R_world_lidar"].T + scan["origin_world"]
    x0, y0, x1, y1 = robot.site.bounds
    assert world[:, 2].min() > -0.01 and world[:, 2].max() < L.WALL_H + 0.01
    assert (world[:, 0] > x0 - 0.01).all() and (world[:, 0] < x1 + 0.01).all()
    assert (world[:, 1] > y0 - 0.01).all() and (world[:, 1] < y1 + 0.01).all()


def test_robot_cannot_walk_through_things(robot):
    robot.set_pose(*robot.site.start_pose)
    for _ in range(100):
        robot.drive(-0.5, 0.0)                         # backwards into the west wall
    assert robot.pose.x > ROBOT_RADIUS - 0.01
    assert robot.collides(*robot.site.ladder("L5").xy)


def test_every_ladder_has_a_reachable_standoff_pose():
    site = L.default_site()
    grid = nav.Grid(site, PLAN_INFLATE)
    assert PLAN_INFLATE > ROBOT_RADIUS
    for lad in site.ladders:
        paths = [grid.plan(site.start_pose[:2], base_pose_for(lad, d)[:2]) for d in STANDOFFS]
        assert any(paths), lad.ladder_id


def test_runs_without_the_downloaded_b2_model(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "B2_XML", tmp_path / "missing.xml")
    r = SimRobot(build_dir=tmp_path)
    assert not r.info["is_b2_model"]
    assert r.data.cam_xpos[r.cam_id][2] == pytest.approx(scene.CAMERA_HEIGHT, abs=1e-3)
    assert len(r.lidar_scan()["xyz"]) > 5000
    r.close()
