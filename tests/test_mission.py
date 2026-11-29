"""The patrol in closed loop on a point robot in a synthetic room: map from a taught drive, then
scans in and velocity commands out through the real localiser, planner and follower. No simulator."""
import ast
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("kiss_icp")

from ssp import follow, mapping  # noqa: E402
from ssp import localize as Z  # noqa: E402
from ssp import mission as MI  # noqa: E402
from ssp.imu import ImuTrack  # noqa: E402
from ssp.interfaces import Observation  # noqa: E402
from ssp.planner import Planner  # noqa: E402

from .synthetic import patch, quaternion, room, skewed_scan, write_run  # noqa: E402

T0 = 100.0
FORWARD = MI.Geometry().lidar_forward_m
ROOT = Path(__file__).resolve().parent.parent


def taught_drive():
    """The LiDAR's path of the mapping drive, for a robot that turns about its body centre as the
    real one does: stand, 2 m ahead, a quarter turn to the left on the spot, 1.5 m ahead."""
    centre = [(2.0 - FORWARD, 2.0, 0.0)] * 5
    centre += [(2.0 - FORWARD + 0.05 * k, 2.0, 0.0) for k in range(1, 41)]
    x, y, _ = centre[-1]
    centre += [(x, y, math.radians(4.0 * k)) for k in range(1, 23)]
    yaw = centre[-1][2]
    centre += [(x + 0.05 * k * math.cos(yaw), y + 0.05 * k * math.sin(yaw), yaw) for k in range(1, 31)]
    centre += [centre[-1]] * 3
    return [(cx + FORWARD * math.cos(a), cy + FORWARD * math.sin(a), a) for cx, cy, a in centre]


class PointRobot:
    """ssp.mission.RobotIO for a holonomic point robot that does exactly what it is told. Its
    LiDAR sees the synthetic room from where it really is; the mission is never told where that is."""

    def __init__(self, world, lidar_start, seed=0):
        x, y, yaw = lidar_start
        self.world, self.rng = world, np.random.default_rng(seed)
        self.x, self.y, self.yaw = x - FORWARD * math.cos(yaw), y - FORWARD * math.sin(yaw), yaw      # body centre, world
        self.t, self.cmd = T0, (0.0, 0.0, 0.0)
        self._scan, self._imu = None, []
        self.truth, self.images = [], 0
        self.junk_until = -1.0                       # until this time the LiDAR returns nonsense
        self.held = False                            # something holds the robot: commands have no effect

    def lidar(self):
        return self.x + FORWARD * math.cos(self.yaw), self.y + FORWARD * math.sin(self.yaw), self.yaw

    def advance(self, dt):
        before, yaw0 = self.lidar(), self.yaw
        vx, vy, wz = (0.0, 0.0, 0.0) if self.held else self.cmd
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        self.x, self.y, self.yaw = self.x + (c * vx - s * vy) * dt, self.y + (s * vx + c * vy) * dt, self.yaw + wz * dt
        xyz, part = skewed_scan(self.world, before, self.lidar(), self.rng)
        if self.t < self.junk_until:
            xyz = self.rng.uniform(-6, 6, xyz.shape)
        self._scan = (xyz, self.t + part * dt)
        for k in range(1, 11):                       # 100 Hz
            yaw = yaw0 + wz * dt * k / 10
            R = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1.0]])
            self._imu.append((self.t + dt * k / 10, *quaternion(R), 0.0, 0.0, wz, 0.0, 0.0, 9.81))
        self.t += dt
        self.truth.append((self.t, *self.lidar()))

    def now(self):
        return self.t

    def scan(self):
        scan, self._scan = self._scan, None
        return scan

    def imu(self):
        rows, self._imu = self._imu, []
        return rows

    def image(self):
        self.images += 1
        return Observation(f"{self.images:06d}", self.t, np.zeros((4, 6, 3), np.uint8), None, (1.0, 1.0, 3.0, 2.0))

    def move(self, vx, vy, wz):
        self.cmd = (vx, vy, wz)

    def stop(self):
        self.cmd = (0.0, 0.0, 0.0)


class Pipeline:
    """Stands in for ssp.patrol.Patrol: remembers what it is given and finds what it is told to find."""
    last_floor = None

    def __init__(self, tracks=()):
        self.seen, self.items, self.notes, self._tracks = [], [], [], list(tracks)

    def observe(self, obs):
        self.seen.append(obs)
        return []

    def tracks(self):
        return self._tracks

    def save_photo(self, obs, suffix=""):
        return f"{obs.name}{suffix}.jpg"

    def add_items(self, track, items, appearance):
        self.items.append((track.track_id, items, appearance))

    def note(self, track, text):
        self.notes.append(text)


class Reader:
    def locate(self, obs):
        return []

    def read(self, obs):
        return None


class Inspector:
    def __init__(self):
        self.views = []

    def inspect(self, views):
        self.views.append(views)
        return {"rails": "looked at"}, "appearance"


class Ladder:
    """A track as the mission uses it."""
    track_id = 7

    def __init__(self, position, facing):
        self.position, self._facing = position, facing

    def facing(self):
        return self._facing

    def view_directions(self):
        return [self._facing]


@pytest.fixture(scope="module")
def taught(tmp_path_factory):
    path = taught_drive()
    run = mapping.Run.load(write_run(tmp_path_factory.mktemp("teach") / "run", room(), path, np.random.default_rng(1), t0=T0))
    return mapping.build(run), path


def a_mission(built, world=None, tracks=(), seed=0, log=lambda text: None):
    io = PointRobot(room() if world is None else world, taught_drive()[0], seed)
    imu = ImuTrack(keep_s=60.0)
    localizer = Z.Localizer.from_map(built, Z.start_pose("map-start", built), imu)
    pipeline, inspector = Pipeline(tracks), Inspector()
    mission = MI.Mission(io, localizer, imu, Planner(built.grid), follow.Follower(lidar_height_m=built.lidar_height_m),
                         pipeline, Reader(), inspector, log=log)
    return mission, io, pipeline, inspector


def to_map(io_truth):
    """The point robot's true LiDAR poses in the map frame (the map starts where the taught drive started)."""
    x0, y0, yaw0 = taught_drive()[0]
    t = np.array(io_truth)
    return np.column_stack([t[:, 0], t[:, 1] - x0, t[:, 2] - y0, t[:, 3] - yaw0])


def test_waypoints_are_taken_every_half_metre_or_twenty_degrees_and_not_from_jitter():
    rng = np.random.default_rng(0)
    standing = np.column_stack([rng.normal(0, 0.01, 200), rng.normal(0, 0.01, 200), rng.normal(0, 0.005, 200)])
    assert len(MI.teach_waypoints(standing)) == 2                                   # the first and the last pose
    straight = np.column_stack([np.linspace(0, 2.0, 201), np.zeros(201), np.zeros(201)])
    wp = MI.teach_waypoints(straight)
    assert [round(p[0], 2) for p in wp] == [0.0, 0.5, 1.0, 1.5, 2.0]
    turn = np.column_stack([np.zeros(361), np.zeros(361), np.radians(np.arange(361))])     # a full turn on the spot
    wp = MI.teach_waypoints(turn)
    steps = np.degrees(np.diff(np.unwrap([p[2] for p in wp])))                      # the path is sampled every degree
    assert len(wp) == 19 and np.all(steps[:-1] >= 20.0 - 1e-6) and np.all(steps <= 21.0 + 1e-6) and steps.sum() == pytest.approx(360.0)
    assert MI.teach_waypoints(straight, every_m=1.0)[1][0] == pytest.approx(1.0)
    assert MI.teach_waypoints(np.zeros((0, 3))) == [] and MI.teach_waypoints([(1.0, 2.0, 0.3)]) == [(1.0, 2.0, 0.3)]


def test_a_waypoint_taught_sideways_or_backwards_becomes_two_goals():
    cfg = follow.FollowerConfig()
    ahead = MI.waypoint_goals((0.0, 0.0, 0.0), (0.5, 0.05, 0.0), cfg)
    assert len(ahead) == 1 and (ahead[0].x, ahead[0].y, ahead[0].yaw) == (0.5, 0.05, 0.0)
    sideways = MI.waypoint_goals((0.0, 0.0, 0.0), (0.0, 0.5, 0.0), cfg)                # taught while stepping to the left
    assert len(sideways) == 2 and sideways[0].yaw == pytest.approx(math.pi / 2) and sideways[1].yaw == 0.0
    backwards = MI.waypoint_goals((0.0, 0.0, 0.0), (-0.5, 0.0, 0.0), cfg)
    assert len(backwards) == 2 and abs(backwards[0].yaw) == pytest.approx(math.pi)
    assert len(MI.waypoint_goals((0.0, 0.0, 0.0), (0.0, 0.25, 0.0), cfg)) == 1        # a small step: the follower may side-step
    assert len(MI.waypoint_goals((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), cfg)) == 1         # a turn on the spot
    step_back = MI.waypoint_goals((1.0, 2.0, 0.0), (0.8, 2.0, 0.3), cfg)              # 0.2 m behind: only its heading is taken
    assert len(step_back) == 1 and (step_back[0].x, step_back[0].y, step_back[0].yaw) == (1.0, 2.0, 0.3)
    turn_then_step = MI.waypoint_goals((0.0, 0.0, 0.0), (0.0, 0.25, 0.5), cfg)        # to the side and turned: the turn first
    assert [(g.x, g.y, g.yaw) for g in turn_then_step] == [(0.0, 0.0, 0.5), (0.0, 0.25, 0.5)]
    assert len(MI.waypoint_goals((0.0, 0.0, 0.0), (0.25, 0.05, 0.3), cfg)) == 1       # ahead and turned: both at once


def test_the_body_centre_is_behind_the_lidar():
    g = MI.Geometry(lidar_forward_m=0.5)
    c = MI.centre_path(np.array([[1.0, 2.0, 0.0], [1.0, 2.0, math.pi / 2]]), g)
    assert np.allclose(c, [[0.5, 2.0, 0.0], [1.0, 1.5, math.pi / 2]])
    assert g.camera_forward_m == pytest.approx(0.58)


def test_the_taught_route_is_walked_with_nothing_but_scans_and_imu(taught):
    built, _ = taught
    mission, io, pipeline, _ = a_mission(built)
    route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
    assert 8 <= len(route) <= 16
    stats = mission.run(route)
    assert stats["waypoints_reached"] == stats["waypoints"] == len(route) and not stats["lost"]
    assert stats["stops"][follow.INVALID] == 0 and stats["stops"][follow.OBSTACLE] == 0 and stats["fixes_invalid"] == 0
    # The pose it steered by against where the robot really was, at every tick.
    est, truth = np.array(mission.track_log), to_map(io.truth)
    assert len(est) == len(truth) and np.allclose(est[:, 0], truth[:, 0])
    assert np.hypot(est[:, 1] - truth[:, 1], est[:, 2] - truth[:, 2]).max() < 0.06
    # It really went to the end of the taught drive ...
    end = np.array(taught_drive()[-1][:2]) - np.array(taught_drive()[0][:2])
    assert np.hypot(truth[:, 1] - end[0], truth[:, 2] - end[1]).min() < 0.20
    # ... and is back at the start, by a planned path, facing as it started.
    assert math.hypot(truth[-1, 1], truth[-1, 2]) < 0.25 and abs(math.degrees(follow.wrap(truth[-1, 3]))) < 8.0
    assert io.cmd == (0.0, 0.0, 0.0)
    # Frames were taken on the way and each got the localiser's pose, not more often than once a second.
    assert 5 <= len(pipeline.seen) <= stats["seconds"] - T0 + 1 and all(o.pose is not None for o in pipeline.seen)
    assert all(o.mount.forward_m == pytest.approx(0.08) for o in pipeline.seen)


def test_a_stretch_taught_while_stepping_sideways_is_walked_nose_first(taught):
    built, _ = taught
    mission, io, _, _ = a_mission(built)
    mission.stand(0.5)
    x, y, yaw = mission.pose
    assert mission.follow_route([(x, y + 0.8, yaw)]) == 1                           # 0.8 m to the left, same heading
    assert not [e for e in mission.events if e["kind"] in (follow.HELD, "leg given up")]
    truth = to_map(io.truth)
    headings = np.degrees(truth[:, 3])
    assert headings.max() > 60.0 and abs(headings[-1]) < 8.0                        # it turned towards the goal, and back
    assert abs(truth[-1, 2] - 0.8) < 0.25


def test_something_that_was_not_there_while_mapping_stops_the_robot_before_it_touches_it(taught):
    built, _ = taught
    crate = [patch([3.4, 1.7, 0], [0, 0.6, 0], [0, 0, 1.0])]                        # across the taught path, 1.4 m ahead of the start
    lines = []
    mission, io, _, _ = a_mission(built, world=room(extra=crate), log=lines.append)
    route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
    stats = mission.run(route)
    assert stats["stops"][follow.OBSTACLE] >= 1 and stats["stops"]["leg given up"] >= 1
    assert stats["waypoints_reached"] < stats["waypoints"]
    # How near the robot really came to the crate (a line from (3.4, 1.7) to (3.4, 2.3)): with its
    # LiDAR and with its body centre. Half the body is 0.23 m wide.
    truth = np.array(io.truth)
    centre = truth[:, 1:3] - FORWARD * np.column_stack([np.cos(truth[:, 3]), np.sin(truth[:, 3])])
    to_crate = lambda xy: np.hypot(xy[:, 0] - 3.4, np.maximum(np.abs(xy[:, 1] - 2.0) - 0.3, 0.0))
    assert to_crate(truth[:, 1:3]).min() > 0.28 and to_crate(centre).min() > 0.28
    # It did not stay there: a later waypoint lay on a straight free line that clears the crate.
    assert truth[:, 1].max() > 3.4 and not stats["lost"]
    stops = [e for e in mission.events if e["kind"] == follow.OBSTACLE]
    assert "LiDAR points in the stop zone" in stops[0]["detail"] and stops[0]["seconds"] >= 5.0
    assert any("STOP (obstacle)" in text for text in lines)


def test_without_a_pose_it_believes_the_robot_stands_and_after_ten_seconds_the_patrol_ends(taught):
    built, _ = taught
    mission, io, _, _ = a_mission(built)
    route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
    mission.stand(0.5)
    assert mission.fix.valid
    io.junk_until = io.t + 3.0                                                      # three seconds of nonsense from the LiDAR
    assert mission.drive(follow.Goal(*route[2]), "a leg") == ""                     # it waits, finds itself again and arrives
    blind = [e for e in mission.events if e["kind"] == follow.INVALID]
    assert len(blind) == 1 and 2.5 <= blind[0]["seconds"] <= 4.5 and "matches the map" in blind[0]["detail"]
    moved_while_blind = [c for t, *c in [(r[0], r[4]) for r in mission.track_log] if not c[0]]
    assert len(moved_while_blind) >= 25
    before = io.lidar()
    io.junk_until = io.t + 60.0
    why = mission.drive(follow.Goal(*route[4]), "another leg")
    assert "no usable pose for 10 s" in why and mission.lost == why
    assert math.dist(io.lidar()[:2], before[:2]) < 0.05                             # it did not walk on
    assert mission.drive(follow.Goal(*route[5]), "after that") == why and not mission.go_to(0.0, 0.0)


def test_a_robot_that_is_held_by_something_it_cannot_see_stops_pushing_after_three_seconds(taught):
    built, _ = taught
    mission, io, _, _ = a_mission(built)
    route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
    mission.stand(0.5)
    io.held = True                                                                  # a pallet's edge, say: below what the LiDAR looks at
    t0 = mission.now
    why = mission.drive(follow.Goal(*route[3]), "a leg")
    assert "no progress for 3 s" in why and 3.0 <= mission.now - t0 <= 4.0
    assert io.cmd == (0.0, 0.0, 0.0) and mission.counts["no progress"] == 1         # it stands, and the stop is logged
    assert not mission.lost                                                         # the patrol goes on with the next waypoint
    io.held = False
    assert mission.drive(follow.Goal(*route[3]), "the same leg, free again") == ""


def test_standing_at_a_goal_or_waiting_for_an_obstacle_is_not_being_stuck(taught):
    built, _ = taught
    crate = [patch([2.9, 1.7, 0], [0, 0.6, 0], [0, 0, 1.0])]                        # 0.9 m ahead of the start, not on the map
    mission, io, _, _ = a_mission(built, world=room(extra=crate))
    route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
    mission.stand(0.5)
    why = mission.drive(follow.Goal(*route[3]), "a leg")
    assert why.startswith("in the way for 5 s") and "no progress" not in mission.counts


def test_a_ladder_is_looked_at_from_in_front_of_its_labelled_side_after_standing_still(taught):
    built, _ = taught
    x0, y0, _ = taught_drive()[0]
    ladder = Ladder((4.0 - x0, 0.3 - y0), math.radians(90))                         # at the south wall, its label faces north
    mission, io, pipeline, inspector = a_mission(built, tracks=[ladder])
    mission.stand(0.5)
    stats = {"labels_located": 0, "labels_read": 0, "no_viewpoint": 0}
    mission.inspect(ladder, stats)
    assert stats["no_viewpoint"] == 0 and len(inspector.views) == 1 and pipeline.items[0][0] == 7
    stand = [e for e in mission.events if e["kind"] == "stand"]
    assert stand and "whole-ladder picture from 1.70 m" in stand[0]["detail"] and stand[0]["seconds"] == 1.0
    # Where the camera really was when the picture was taken: 1.7 m in front of the ladder, looking at it.
    obs = inspector.views[0][0][0]
    shot = next(r for r in io.truth if abs(r[0] - obs.stamp) < 0.05)
    cam = (shot[1] + 0.08 * math.cos(shot[3]), shot[2] + 0.08 * math.sin(shot[3]))
    assert math.dist(cam, (4.0, 0.3)) == pytest.approx(1.7, abs=0.22)
    assert abs(math.degrees(follow.wrap(shot[3] - math.radians(-90)))) < 8.0
    assert abs(cam[0] - 4.0) < 0.25                                                 # straight in front, not from the side
    still = [r for r in io.truth if obs.stamp - 0.9 < r[0] <= obs.stamp]
    assert max(math.dist(r[1:3], shot[1:3]) for r in still) < 1e-9                  # it stood for the second before


NAVIGATION_MODULES = ("mission", "planner", "follow", "localize", "mapping", "motion", "imu", "navconfig", "gridmap", "coverage")


@pytest.mark.parametrize("module", NAVIGATION_MODULES)
def test_the_navigation_stack_imports_no_simulator_and_reads_no_truth(module):
    """Steps 1 to 5 get scans, IMU samples and images, nothing else. This test fails if one of
    their modules imports the simulator or touches the truth that simulated data carries along."""
    tree = ast.parse((ROOT / "ssp" / f"{module}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name == "sim" or a.name.startswith("sim.") for a in node.names), f"ssp/{module}.py imports the simulator"
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").split(".")[0] == "sim", f"ssp/{module}.py imports from the simulator"
        if isinstance(node, ast.Attribute):
            assert node.attr not in ("truth", "footprints", "ground_truth"), f"ssp/{module}.py reads .{node.attr} (line {node.lineno})"
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node is not ast.get_docstring(tree, clean=False):
            assert node.value not in ("poses.csv", "ground_truth.json"), f"ssp/{module}.py opens {node.value}"


def test_importing_the_mission_loads_no_simulator_module():
    code = "import sys, ssp.mission, ssp.planner, ssp.follow, ssp.localize, ssp.mapping; " \
           "bad = [m for m in sys.modules if m == 'sim' or m.startswith('sim.') or m == 'mujoco']; " \
           "print(bad); sys.exit(1 if bad else 0)"
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_turn_on_the_spot_is_four_waypoints_with_spot_deg_and_still_a_full_turn():
    turn = np.column_stack([np.zeros(361), np.zeros(361), np.radians(np.arange(361))])
    wp = MI.teach_waypoints(turn, spot_deg=90.0)
    steps = np.degrees(np.diff(np.unwrap([p[2] for p in wp])))
    assert len(wp) == 5 and steps.sum() == pytest.approx(360.0) and np.all(steps <= 90.0 + 1e-6)
    moving = np.column_stack([np.linspace(0, 2.0, 201), np.zeros(201), np.radians(np.linspace(0, 90, 201))])
    assert MI.teach_waypoints(moving, spot_deg=90.0) == MI.teach_waypoints(moving)   # on the move: every 20 deg as before


def test_waypoints_next_to_one_that_was_given_up_are_skipped():
    from types import SimpleNamespace
    tried, events = [], []

    def drive(goal, what=""):
        tried.append((round(goal.x, 2), round(goal.y, 2)))
        if goal.x == 1.0:
            return "in the way for 5 s: obstacle"
        fake.pose = (goal.x, goal.y, goal.yaw or 0.0)
        return ""

    def go_to(x, y, yaw=None, what=""):
        tried.append((round(x, 2), round(y, 2)))
        fake.pose = (x, y, yaw)
        return True

    fake = SimpleNamespace(lost=None, pose=(0.0, 0.0, 0.0), observing=False, config=MI.MissionConfig(),
                           follower=SimpleNamespace(config=follow.FollowerConfig()), drive=drive, go_to=go_to,
                           _event=lambda kind, detail, **k: events.append(kind))
    # waypoint 2 is blocked; 3 and 4 are the same spot (a turn); 5 is 1.5 m further on
    route = [(0.5, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 0.0, 1.57), (1.1, 0.1, 3.14), (2.5, 0.0, 0.0)]
    reached = MI.Mission.follow_route(fake, route)
    assert reached == 2 and events.count("skipped") == 2
    assert (1.1, 0.1) not in tried and tried[-1] == (2.5, 0.0)       # not walked to; planned straight to the next free one
    assert tried[2:4] == [(0.5, 0.0), (0.5, 0.0)]                     # their headings taken where the robot stood
