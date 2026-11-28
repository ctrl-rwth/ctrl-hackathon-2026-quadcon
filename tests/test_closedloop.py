"""The simulated robot behind ssp.mission.RobotIO, and what a closed-loop run is scored with."""
import math

import numpy as np
import pytest

mujoco = pytest.importorskip("mujoco")
pytest.importorskip("cv2")

from sim import closedloop, scene  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402
from sim.score import Frame  # noqa: E402
from ssp import gridmap  # noqa: E402
from ssp.interfaces import CameraMount  # noqa: E402
from ssp.motion import pose_to_2d  # noqa: E402


@pytest.fixture()
def robot(tmp_path):
    r = SimRobot(build_dir=tmp_path, sensors=S.BAG)
    yield r
    r.close()


def frame_at(x, y, yaw):
    """The map frame of a drive that started with its LiDAR at (x, y, yaw) in the world."""
    c, s = math.cos(yaw), math.sin(yaw)
    return Frame(np.array([[c, -s], [s, c]]), np.array([x, y]))


def test_the_mission_is_handed_scans_imu_samples_and_images_and_never_a_pose(robot):
    io = closedloop.SimIO(robot)
    t0, start = robot.time, (robot.pose.x, robot.pose.y)
    io.move(0.3, 0.0, 0.4)
    io.advance(0.1)
    assert io.now() == pytest.approx(t0 + 0.1) and math.dist((robot.pose.x, robot.pose.y), start) == pytest.approx(0.03, abs=1e-6)
    xyz, t = io.scan()
    assert xyz.shape[1] == 3 and len(xyz) == len(t) > 10000 and len(io.rings) == len(t)
    assert t.min() >= t0 - 1e-9 and t.max() <= t0 + 0.1 + 1e-9                   # the revolution that ran during the step
    assert io.scan() is None                                                    # handed out once
    rows = io.imu()
    assert len(rows) == 10 and len(rows[0]) == 11 and t0 < rows[0][0] <= rows[-1][0] <= t0 + 0.1 + 1e-9
    assert io.imu() == []
    obs = io.image()
    assert obs.pose is None and obs.mount == CameraMount() and obs.yaw_rate == 0.0
    assert obs.colour.ndim == 3 and obs.depth is not None and obs.truth is not None     # truth: for the stand-in readers only
    io.stop()
    io.advance(0.1)
    assert (robot.pose.x, robot.pose.y) == pytest.approx((start[0] + 0.03, start[1]), abs=1e-6)


def test_the_true_lidar_pose_is_kept_for_scoring_and_sits_ahead_of_the_body(robot):
    io = closedloop.SimIO(robot)
    io.move(0.0, 0.0, 0.5)
    for _ in range(5):
        io.advance(0.1)
    assert len(io.truth) == 5 and io.truth[-1][0] == pytest.approx(robot.time)
    t, x, y, yaw = io.truth[-1]
    assert yaw == pytest.approx(robot.pose.yaw)
    assert math.dist((x, y), (robot.pose.x, robot.pose.y)) == pytest.approx(scene.HEAD_X)
    assert math.atan2(y - robot.pose.y, x - robot.pose.x) == pytest.approx(robot.pose.yaw, abs=1e-9)


def test_a_move_the_simulator_refuses_is_counted(robot):
    io = closedloop.SimIO(robot)
    for _ in range(3):
        io.advance(0.1)                                                         # standing: nothing is refused
    assert io.refused == 0 and robot.collision_summary()["collisions"] == 0
    for _ in range(400):                                                        # straight ahead until something is in the way
        io.move(0.6, 0.0, 0.0)
        io.advance(0.1)
    assert io.refused >= 1
    assert robot.collision_summary()["obstacle"] == 1                           # one contact, however long the robot pushed
    assert robot.collision_summary()["contact_steps"] == io.refused


def test_the_truth_localiser_answers_in_the_map_frame(robot):
    io = closedloop.SimIO(robot)
    lx, ly, lyaw = io.lidar_truth()
    frame = frame_at(lx, ly, lyaw)                                              # a map that starts here
    loc = closedloop.TruthLocalizer(io, frame, 0.72)
    io.advance(0.1)
    fix = loc.update(*io.scan())
    assert fix.valid and fix.rotation_from == "truth" and fix.stamp == pytest.approx(robot.time, abs=1e-3)    # the scan's last point
    assert pose_to_2d(fix.pose) == pytest.approx((0.0, 0.0, 0.0), abs=1e-9) and fix.pose[2, 3] == pytest.approx(0.72)
    io.move(0.3, 0.0, 0.5)
    for _ in range(10):
        io.advance(0.1)
    fix = loc.update(*io.scan())
    x, y, yaw = pose_to_2d(fix.pose)
    back = frame.to_world(np.array([[x, y]]))[0]
    assert back == pytest.approx(io.lidar_truth()[:2], abs=1e-9) and yaw + frame.turn == pytest.approx(io.lidar_truth()[2], abs=1e-9)


def test_the_floor_plan_grid_has_walls_where_the_site_has_them(robot):
    site = robot.site
    x0, y0, x1, y1 = site.bounds
    like = gridmap.GridMap((-3.0, -3.0), np.zeros((int((x1 - x0 + 4) / 0.1), int((y1 - y0 + 4) / 0.1)), np.uint8), 0.1)
    frame = frame_at(*site.start_pose)                                          # the map starts on the site's start pose
    grid = closedloop.floorplan_grid(site, frame, like)
    assert grid.cells.shape == like.cells.shape and grid.origin == like.origin and set(np.unique(grid.cells)) == {gridmap.FREE, gridmap.OCCUPIED}
    assert grid.cells[grid.index(0.0, 0.0)] == gridmap.FREE                     # where the robot stands
    outside = frame.to_map(np.array([[x0 - 0.5, (y0 + y1) / 2]]))[0]
    assert grid.cells[grid.index(*outside)] == gridmap.OCCUPIED
    for (cx, cy), _, _ in list(site.footprints())[:5]:                          # the middle of a wall, a box, a ladder
        inside = frame.to_map(np.array([[cx, cy]]))[0]
        assert grid.cells[grid.index(*inside)] == gridmap.OCCUPIED


def test_pose_errors_are_measured_in_the_world_and_invalid_poses_apart():
    frame = frame_at(2.0, 1.0, math.radians(90))
    truth = [(0.1 * k, 2.0, 1.0 + 0.05 * k, math.radians(90)) for k in range(1, 21)]      # the LiDAR walks north
    track = [(0.1 * k, 0.05 * k + 0.03, 0.0, math.radians(2), 1) for k in range(1, 21)]   # believed: 3 cm ahead, 2 deg turned
    track[9] = (1.0, 0.0, 0.0, 0.0, 0)                                                    # one INVALID fix: the old pose is handed out
    errors = closedloop.pose_errors(track, truth, frame)
    assert errors["fixes"] == 20 and errors["valid"] == 19 and errors["invalid"] == 1
    assert errors["position_error_m"]["rms"] == pytest.approx(0.03) and errors["position_error_m"]["max"] == pytest.approx(0.03)
    assert errors["heading_error_deg"]["max"] == pytest.approx(2.0)
    assert errors["position_error_while_invalid_m"]["max"] == pytest.approx(0.5)
    assert closedloop.pose_errors([], truth, frame) == {"fixes": 0}


def test_the_body_outline_is_scored_apart_from_the_simulators_disc(robot):
    site = robot.site
    x, y, yaw = site.start_pose
    head = lambda cx, cy, a: (0.0, cx + scene.HEAD_X * math.cos(a), cy + scene.HEAD_X * math.sin(a), a)     # a truth row for a body centre
    free = closedloop.body_contacts([head(x, y, yaw)], site)
    assert free["contacts"] == 0 and free["ticks"] == 0 and free["least_clearance_m"] > 0.1 and free["outline_m"] == [1.10, 0.45]
    (cx, cy), (sx, sy), _ = next(iter(site.footprints()))                       # the middle of the first footprint
    inside = closedloop.body_contacts([head(x, y, yaw), head(cx, cy, 0.0), head(cx, cy, 0.0), head(x, y, yaw), head(cx, cy, 0.0)], site)
    assert inside["contacts"] == 2 and inside["ticks"] == 3 and inside["least_clearance_m"] == 0.0
    x0 = site.bounds[0]
    nose_out = closedloop.body_contacts([head(x0 + 0.5, y, math.pi)], site)     # 0.5 m from the edge, nose towards it: 0.55 m of body
    assert nose_out["contacts"] == 1
    assert closedloop.body_contacts([], site) == {"ticks_scored": 0}

