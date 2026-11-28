"""What the two ROS nodes do, tested without ROS (ros/core.py), and the rule that keeps the
follower in dry run."""
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("kiss_icp")
pytest.importorskip("yaml")

from ros import core  # noqa: E402
from ssp import follow, mapping, navconfig  # noqa: E402

from .synthetic import room, write_run  # noqa: E402
from .test_mission import T0, PointRobot, taught_drive, to_map  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = {"localisation": {"start_pose": "map-start"}}


@pytest.fixture(scope="module")
def map_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ros")
    run = mapping.Run.load(write_run(folder / "run", room(), taught_drive(), np.random.default_rng(1), t0=T0))
    return mapping.build(run).save(folder / "map")


def test_without_arm_the_commands_go_to_the_dry_topic_whatever_the_settings_say():
    assert core.command_topic(core.RosConfig(), armed=False) == "/ssp/cmd_vel_dry"
    assert core.command_topic(core.RosConfig(command_topic="/cmd_vel"), armed=False) == "/ssp/cmd_vel_dry"


def test_arm_without_a_command_topic_in_the_settings_is_refused():
    for missing in (None, "", "   "):
        with pytest.raises(core.NotArmed, match="ros.command_topic"):
            core.command_topic(core.RosConfig(command_topic=missing), armed=True)
    with pytest.raises(core.NotArmed, match="not a robot"):
        core.command_topic(core.RosConfig(command_topic="/ssp/cmd_vel_dry"), armed=True)
    assert core.command_topic(core.RosConfig(command_topic=" /cmd_vel "), armed=True) == "/cmd_vel"


def test_the_settings_in_the_repo_name_no_command_topic():
    cfg = navconfig.section(navconfig.load(), "ros", core.RosConfig)
    assert cfg.command_topic is None and cfg.scan_topic == "/scan_cloud" and cfg.imu_topic == "/imu/data"
    assert (cfg.limits.vx, cfg.limits.vy, cfg.limits.wz) == (0.6, 0.3, 1.0)


def test_the_follow_node_started_with_arm_and_no_topic_exits_before_anything_runs(map_dir):
    """The whole node, as a process. It must refuse before it touches ROS, so this works without ROS."""
    done = subprocess.run([sys.executable, str(ROOT / "ros" / "follow_node.py"), "--map", str(map_dir), "--arm"],
                          capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert done.returncode == 2 and "REFUSED" in done.stderr and "ros.command_topic" in done.stderr


def test_point_times_are_read_as_the_driver_gives_them():
    absolute = np.zeros(4, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "<f4"), ("ring", "<u2"), ("timestamp", "<f8")])
    absolute["x"], absolute["timestamp"] = [1.0, 2.0, np.nan, 4.0], [100.01, 100.02, 100.03, 100.04]
    xyz, t = core.scan_points(absolute, header_stamp=100.0)
    assert xyz.shape == (3, 3) and t.tolist() == [100.01, 100.02, 100.04]             # the organisers' bag; the NaN point is dropped
    relative = np.zeros(2, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("t", "<f4")])
    relative["t"] = [0.0, 0.05]
    assert core.scan_points(relative, 200.0)[1] == pytest.approx([200.0, 200.05])
    plain = np.zeros(2, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4")])
    assert core.scan_points(plain, 300.0)[1].tolist() == [300.0, 300.0]                # no times: the scan cannot be unbent


def test_the_two_cores_walk_the_taught_route_in_closed_loop(map_dir):
    """Scans and IMU samples into LocalizeCore, its poses and the scans into FollowCore, its
    commands into a point robot: what the two nodes do together, without the messages."""
    locate, follower = core.LocalizeCore(map_dir, SETTINGS), core.FollowCore(map_dir, SETTINGS)
    robot = PointRobot(room(), taught_drive()[0])
    assert follower.tick(robot.now()).stop == follow.INVALID                    # no pose yet: zero
    for _ in range(3000):
        robot.advance(0.1)
        for row in robot.imu():
            locate.on_imu(row[0], row[1:5], row[5:8], row[8:11])
        xyz, t = robot.scan()
        fix = locate.on_scan(xyz, t)
        assert fix.valid, fix.why
        follower.on_pose(fix.stamp, fix.x, fix.y, fix.yaw)
        follower.on_scan(float(t.max()), xyz)
        cmd = follower.tick(robot.now())
        robot.move(cmd.vx, cmd.vy, cmd.wz)
        if follower.finished:
            break
    assert follower.finished and follower.reached == len(follower.route) and not follower.events
    truth = to_map(robot.truth)
    end = np.array(taught_drive()[-1][:2]) - np.array(taught_drive()[0][:2])
    assert math.hypot(truth[-1, 1] - end[0], truth[-1, 2] - end[1]) < 0.25           # it really is where the taught drive ended
    last = follower.tick(robot.now())
    assert last.zero and last.stop == follow.NO_GOAL and "finished" in last.detail
    state = follower.state(robot.now(), last, (0.0, 0.0, 0.0), armed=False)
    assert state["armed"] is False and state["waypoint"] == state["of"] == len(follower.route) and state["goal"] is None


def test_an_old_pose_or_an_invalid_one_gives_a_zero_command(map_dir):
    follower = core.FollowCore(map_dir, SETTINGS)
    x, y, yaw = follower.route[0]
    lidar = (x + follower.geometry.lidar_forward_m * math.cos(yaw), y + follower.geometry.lidar_forward_m * math.sin(yaw), yaw)
    follower.on_pose(10.0, *lidar)
    follower.on_scan(10.0, np.zeros((0, 3)))
    assert follower.tick(10.05).stop in ("", follow.ARRIVED)                    # fresh: it works on the route
    assert follower.tick(10.5).stop == follow.STALE                            # the same pose, 0.5 s later
    follower.on_pose(10.5, *lidar, valid=False, why="only 40 % of the scan matches the map")
    follower.on_scan(10.5, np.zeros((0, 3)))
    stopped = follower.tick(10.55)
    assert stopped.zero and stopped.stop == follow.INVALID and "40 %" in stopped.detail
    assert [e["kind"] for e in follower.events][-2:] == [follow.STALE, follow.INVALID]


def test_the_state_line_of_a_fix_can_be_written_as_json(map_dir):
    import json
    locate = core.LocalizeCore(map_dir, SETTINGS)
    robot = PointRobot(room(), taught_drive()[0])
    robot.advance(0.1)
    fix = locate.on_scan(*robot.scan())
    line = json.loads(json.dumps(locate.state(fix)))
    assert line["valid"] is True and line["why"] == "" and 0.9 < line["inlier_share"] <= 1.0 and line["runtime_ms"] > 0
    junk = locate.on_scan(np.random.default_rng(0).uniform(-6, 6, (3000, 3)), np.full(3000, robot.now() + 0.1))
    line = json.loads(json.dumps(locate.state(junk)))
    assert line["valid"] is False and line["why"] and line["age_s"] is not None


# ------------------------------------------------------------------ one goal straight ahead (the first test on a robot)
def test_one_goal_straight_ahead_is_planned_at_the_first_valid_pose(map_dir):
    from ssp import planner
    c = core.FollowCore(map_dir, SETTINGS, ahead_m=1.0)
    assert c.route == [] and "waiting" in c.plan_why
    assert c.tick(T0).stop == follow.INVALID                           # no pose: nothing to plan from, zero command
    x, y, yaw = (float(v) for v in c.built.path[0])
    f = c.geometry.lidar_forward_m
    c.on_pose(T0, x + f * math.cos(yaw), y + f * math.sin(yaw), yaw)   # the LiDAR's pose, as the localiser gives it
    want = (x + math.cos(yaw), y + math.sin(yaw))
    plan = planner.Planner(c.built.grid, c.planner_config).plan((x, y), want)
    if plan.ok:
        assert c.route and math.hypot(c.route[-1][0] - plan.goal[0], c.route[-1][1] - plan.goal[1]) < 1e-9
        assert math.hypot(c.route[-1][0] - want[0], c.route[-1][1] - want[1]) <= c.planner_config.goal_snap_m + 1e-9
        assert c.events[-1]["kind"] == "plan"
        route = list(c.route)
        c.on_pose(T0 + 0.1, x + f * math.cos(yaw) + 0.3, y + f * math.sin(yaw), yaw)      # a later pose does not plan again
        assert c.route == route
    else:
        assert c.route == [] and "no way" in c.plan_why and c.tick(T0 + 0.05).vx == 0.0


def test_a_goal_ahead_that_cannot_be_reached_leaves_the_command_at_zero_and_says_why(map_dir):
    c = core.FollowCore(map_dir, SETTINGS, ahead_m=60.0)               # far outside the map
    x, y, yaw = (float(v) for v in c.built.path[0])
    c.on_pose(T0, x, y, yaw)
    assert c.route == [] and "no way to the point 60.0 m ahead" in c.plan_why
    cmd = c.tick(T0 + 0.05)
    assert (cmd.vx, cmd.vy, cmd.wz) == (0.0, 0.0, 0.0) and "no way" in cmd.detail


def test_the_nodes_end_without_a_traceback_on_sigint_and_on_a_second_signal(map_dir, tmp_path):
    """The two nodes as processes, in dry run. Needs ROS; nothing they publish reaches a robot."""
    import os
    import signal
    import time
    pytest.importorskip("rclpy")
    env = {**os.environ, "ROS_DOMAIN_ID": os.environ.get("SSP_TEST_DOMAIN_ID", "87"), "ROS_LOCALHOST_ONLY": "1"}
    for script, signals, last in (("localize_node.py", [signal.SIGINT], "ssp_localize: 0 of 0 scans"),
                                  ("follow_node.py", [signal.SIGINT, signal.SIGTERM, signal.SIGINT], "the last command sent was zero"),
                                  ("follow_node.py", [signal.SIGTERM], "the last command sent was zero")):
        p = subprocess.Popen([sys.executable, str(ROOT / "ros" / script), "--map", str(map_dir), "--log", str(tmp_path / "node.jsonl")],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=tmp_path)
        time.sleep(5.0)
        for s in signals:
            p.send_signal(s)
            time.sleep(0.12)                 # the next one lands inside the shutdown: that used to end in a traceback
        out, err = p.communicate(timeout=30)
        assert p.returncode == 0, (script, err[-600:])
        assert "Traceback" not in out + err, (script, err[-800:])
        assert last in out, (script, out[-300:])


# ------------------------------------------------------------------ click-to-go (RViz's two tools)
def _click_core(map_dir):
    c = core.FollowCore(map_dir, SETTINGS, click=True)
    x, y, yaw = (float(v) for v in c.built.path[0])
    f = c.geometry.lidar_forward_m
    c.on_pose(T0, x, y, yaw)                              # the LiDAR at the map's start: the body centre is f behind it
    return c, (x - f * math.cos(yaw), y - f * math.sin(yaw), yaw)


def test_without_a_goal_there_is_no_motion_and_a_clicked_goal_is_planned(map_dir):
    c, base = _click_core(map_dir)
    cmd = c.tick(T0 + 0.05)
    assert cmd.zero and c.route == [] and "no goal yet" in cmd.detail
    ok, why = c.set_goal(base[0] + 1.3, base[1], math.radians(90.0), T0 + 0.1)
    assert ok and "accepted" in why and c.route and abs(c.route[-1][2] - math.radians(90.0)) < 1e-9     # arrives facing the arrow
    assert c.plan_points[0] == tuple(c.pose[:2]) and math.hypot(c.plan_points[-1][0] - base[0] - 1.3, c.plan_points[-1][1] - base[1]) <= 0.5
    c.on_scan(T0 + 0.1, np.zeros((0, 3)))
    assert c.tick(T0 + 0.15).vx > 0.0                      # it goes
    first = list(c.route)
    ok, _ = c.set_goal(base[0] + 0.6, base[1], None, T0 + 0.2)                  # a new goal replaces the old one
    assert ok and c.route != first and c.index == 0 and abs(c.route[-1][0] - base[0] - 0.6) <= 0.5


def test_a_goal_in_an_obstacle_out_of_the_map_too_far_or_without_a_way_is_refused_and_the_robot_stands(map_dir):
    from ssp import gridmap
    c, base = _click_core(map_dir)
    grid = c.built.grid
    assert c.set_goal(base[0] + 1.0, base[1], None, T0)[0]                       # a goal is being walked to ...
    occupied = np.argwhere(grid.cells == gridmap.OCCUPIED)
    near = min(occupied, key=lambda ij: math.hypot(grid.centre(*ij)[0] - base[0], grid.centre(*ij)[1] - base[1]))
    ok, why = c.set_goal(*grid.centre(*near), None, T0 + 1)
    assert not ok and "not in a free map cell: an obstacle" in why
    assert c.route == [] and c.tick(T0 + 1.05).zero and "refused" in c.tick(T0 + 1.05).detail        # ... and the refused click ends it
    unknown = np.argwhere(grid.cells == gridmap.UNKNOWN)
    seen = [ij for ij in unknown if math.hypot(grid.centre(*ij)[0] - base[0], grid.centre(*ij)[1] - base[1]) < 5.5]
    if seen:
        assert "never seen while mapping" in c.set_goal(*grid.centre(*seen[0]), None, T0 + 2)[1]
    assert "outside the map" in c.set_goal(grid.origin[0] - 1.0, base[1], None, T0 + 3)[1]
    ok, why = c.set_goal(base[0] + 30.0, base[1], None, T0 + 4)
    assert not ok and "30.0 m away, at most 6 m" in why
    # No way there: a free cell that walls shut in. The cell is free, the planner finds no path.
    cells = grid.cells.copy()
    i, j = grid.index(base[0] + 1.5, base[1])
    cells[i - 6:i + 7, j - 6:j + 7] = gridmap.OCCUPIED
    cells[i - 5:i + 6, j - 5:j + 6] = gridmap.FREE
    c.built.grid = gridmap.GridMap(grid.origin, cells, grid.cell_m)
    ok, why = c.set_goal(*grid.centre(i, j), None, T0 + 5)
    assert not ok and "no way there" in why and c.route == []
    fresh = core.FollowCore(map_dir, SETTINGS, click=True)                       # and without a pose nothing is planned at all
    assert "no valid pose" in fresh.set_goal(0.5, 0.0, None, T0)[1]


def test_the_grid_becomes_an_occupancy_grid_row_by_row(map_dir):
    from ssp import gridmap
    grid = gridmap.GridMap((1.0, 2.0), np.array([[gridmap.FREE, gridmap.OCCUPIED, gridmap.UNKNOWN],
                                                 [gridmap.FREE, gridmap.FREE, gridmap.UNKNOWN]], np.uint8), 0.1)       # 2 cells along x, 3 along y
    width, height, cell, origin, data = core.occupancy(grid)
    assert (width, height, cell, origin) == (2, 3, 0.1, (1.0, 2.0))
    assert data == [0, 0, 100, 0, -1, -1]                                         # row y=0: x=0, x=1; then y=1; then y=2
    pose = np.eye(4)
    pose[:3, 3] = (1.0, 2.0, 0.5)
    assert core.scan_in_map(np.zeros((10000, 3)), pose).shape == (3334, 3) and len(core.scan_in_map(np.zeros((4001, 3)), pose)) <= core.SCAN_MAP_POINTS
    assert core.scan_in_map(np.ones((3, 3)), pose)[0].tolist() == [2.0, 3.0, 1.5]


def test_click_to_go_with_real_messages_in_closed_loop(map_dir, tmp_path):
    """The two nodes as processes, a simulated robot, and the messages RViz's two tools send
    (tests/click_to_go_sim.py). Needs ROS; nothing here can reach a robot."""
    import json
    import os
    import signal
    for name in ("rclpy", "nav_msgs.msg", "tf2_ros"):
        pytest.importorskip(name)
    settings = tmp_path / "nav.yaml"
    settings.write_text("localisation:\n  start_pose: [1.6, 1.2, 70]\n"          # wrong on purpose: /initialpose has to put it right
                        "follower:\n  speed_fraction: 1.0\n"
                        "ros:\n  command_topic: /cmd_vel\n  max_vx: 0.2\n  max_vy: 0.2\n  max_wz: 0.3\n"
                        "unitree:\n  max_vx: 0.2\n  max_vy: 0.2\n  max_wz: 0.3\n", encoding="utf-8")
    env = {**os.environ, "ROS_DOMAIN_ID": os.environ.get("SSP_TEST_DOMAIN_ID", "87"), "ROS_LOCALHOST_ONLY": "1", "OMP_NUM_THREADS": "2"}
    logs = {n: open(tmp_path / f"{n}.log", "w") for n in ("localize", "follow", "sim")}
    nodes = [subprocess.Popen([sys.executable, str(ROOT / "ros" / "localize_node.py"), "--map", str(map_dir), "--config", str(settings),
                               "--log", str(tmp_path / "l.jsonl")], stdout=logs["localize"], stderr=subprocess.STDOUT, env=env, cwd=tmp_path),
             subprocess.Popen([sys.executable, str(ROOT / "ros" / "follow_node.py"), "--map", str(map_dir), "--config", str(settings),
                               "--arm", "--click", "--log", str(tmp_path / "f.jsonl")], stdout=logs["follow"], stderr=subprocess.STDOUT, env=env, cwd=tmp_path)]
    try:
        sim = subprocess.run([sys.executable, "-m", "tests.click_to_go_sim", "--out", str(tmp_path / "result.json")],
                             stdout=logs["sim"], stderr=subprocess.STDOUT, env=env, cwd=ROOT, timeout=260)
    finally:
        for p in nodes:
            p.send_signal(signal.SIGINT)
        codes = [p.wait(timeout=30) for p in nodes]
        for f in logs.values():
            f.close()
    tail = lambda n: (tmp_path / f"{n}.log").read_text()[-1500:]
    assert sim.returncode == 0, tail("sim")
    r = json.loads((tmp_path / "result.json").read_text())
    print(json.dumps(r, indent=1))
    assert codes == [0, 0] and "Traceback" not in tail("localize") + tail("follow"), tail("follow")
    assert r["fixes_before_initialpose"]["valid"] == 0, r                         # the wrong start pose is not believed
    assert r["localised_after_initialpose"] and r["no_motion_without_a_goal"], (r, tail("localize"))
    assert r["goal_ok"]["accepted"] and r["goal_ok_reached"], (r, tail("follow"))
    assert r["top_speed_m_s"] <= 0.2 + 1e-6 and r["top_turn_rad_s"] <= 0.3 + 1e-6            # the caps of the settings
    assert not r["goal_in_obstacle"]["accepted"] and "not in a free map cell" in r["goal_in_obstacle"]["why"]
    assert not r["goal_too_far"]["accepted"] and "at most 6 m" in r["goal_too_far"]["why"]
    assert r["goal_in_obstacle_moved_m"] < 0.05 and r["goal_too_far_moved_m"] < 0.05 and r["goal_in_obstacle_commanded"] == 0.0 == r["goal_too_far_commanded"]
    assert r["map"]["frame"] == "map" and r["map"]["free"] > 100 and r["map"]["occupied"] > 10
    assert r["plans_poses"][0] >= 2 and r["plans_poses"][-1] == 0                 # the plan, then wiped by the refused goals
    assert r["base_tf"]["n"] > 10 and math.hypot(r["base_tf"]["last"][0] - r["truth_after_goal_ok"][0], r["base_tf"]["last"][1] - r["truth_after_goal_ok"][1]) < 0.25
    assert r["scan_in_map"]["frame"] == "map" and r["scan_in_map"]["n"] >= 5 and r["scan_in_map"]["fastest_gap_s"] >= 0.4      # 2 Hz at most
