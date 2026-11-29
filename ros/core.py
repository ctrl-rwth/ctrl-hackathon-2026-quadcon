"""What the two ROS nodes do, without ROS, so that it can be tested and run on a recording.

    LocalizeCore   IMU samples and scans in, one Fix per scan out (ssp/localize.py in a fixed map)
    FollowCore     poses, scans and the clock in, one velocity command per tick out
                   (ssp/follow.py along the taught route of the map)

ros/localize_node.py and ros/follow_node.py turn messages into these calls and back and do
nothing else. tools/bag_dry_run.py makes the same calls from an extracted bag.

Only the route is walked here: no camera, no inspection. That is the part that has to be
proven on the robot first, and the only part that could move it.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ssp import follow, localize, mapping, mission, navconfig, planner
from ssp.imu import ImuTrack
from ssp.interfaces import SpeedLimits

DRY_TOPIC = "/ssp/cmd_vel_dry"          # where commands go unless the node is armed. Nothing on the robot listens here


STOP = threading.Event()                # set by SIGINT and SIGTERM: the node's loop ends, then its `finally` runs


def init_ros(rclpy, ros_args: list[str]) -> None:
    """rclpy.init without rclpy's own signal handlers; SIGINT and SIGTERM only set STOP.

    With rclpy's handlers Ctrl-C shuts the ROS context down BEFORE Python sees it: a node can
    then publish nothing more, not even a last stop (tried under Jazzy: the publish in the
    `finally` block raised and nothing went out). Without them the context stays up until the
    node shuts it down itself.
    The handler sets a flag and raises nothing. It used to raise KeyboardInterrupt, which
    arrives at whatever line is running: a second signal (ros2 launch sends SIGINT and then
    SIGTERM, a person presses Ctrl-C twice) landed inside the `finally` block and ended the
    node with a traceback, possibly before its last stop command. Now a signal can come any
    number of times; `spin` below returns within 0.1 s and the shutdown runs once, to its end."""
    import signal

    def stop(signum, frame):
        STOP.set()

    STOP.clear()
    signal.signal(signal.SIGINT, stop)               # set explicitly: a shell that starts the node in the background has it ignored
    signal.signal(signal.SIGTERM, stop)
    try:
        from rclpy.signals import SignalHandlerOptions
        rclpy.init(args=ros_args, signal_handler_options=SignalHandlerOptions.NO)
    except (ImportError, TypeError):                 # an rclpy without that option: its handlers stay
        rclpy.init(args=ros_args)


def spin(rclpy, node, until=None) -> None:
    """rclpy.spin in steps of 0.1 s, until SIGINT or SIGTERM (STOP), until the context is shut
    down, or until `until()` is true. One long wait would not end on Ctrl-C while no message
    and no timer comes (drivers not running, or a bag that has finished: tried, the nodes could
    only be killed)."""
    while rclpy.ok() and not STOP.is_set() and not (until is not None and until()):
        rclpy.spin_once(node, timeout_sec=0.1)


def shutdown(rclpy, node) -> None:
    """The end of every node, after its last command is out: never raises, and from here on a
    signal does nothing.

    rclpy.shutdown puts the signal handlers back to the system's default, under which SIGINT
    kills the process on the spot: a second Ctrl-C a quarter of a second after the first ended
    the node with "killed by signal 2" instead of exit code 0 (found by the test that sends
    three signals 0.12 s apart). Nothing is lost by ignoring signals here: the stop command has
    been sent, only closing is left."""
    import signal

    def ignore():
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)

    for step in (ignore, node.destroy_node, lambda: rclpy.shutdown() if rclpy.ok() else None, ignore):
        try:
            step()
        except Exception as e:                       # a context that is already gone, a node destroyed twice
            print(f"shutdown: {type(e).__name__}: {e}", flush=True)


class NotArmed(RuntimeError):
    """--arm was given but the configuration does not allow real output."""


@dataclass
class RosConfig:
    """Section `ros:` of config/nav.yaml."""
    scan_topic: str = "/scan_cloud"            # sensor_msgs/PointCloud2 with x, y, z and a time per point (the organisers' bag)
    imu_topic: str = "/imu/data"               # sensor_msgs/Imu (the organisers' bag)
    map_frame: str = "map"
    lidar_frame: str = "lidar_link"            # frame of the point cloud in the organisers' bag
    pose_topic: str = "/ssp/pose"              # geometry_msgs/PoseStamped: the LiDAR in the map, VALID fixes only
    state_topic: str = "/ssp/localisation"     # std_msgs/String, JSON: one line per scan, valid or not, and why
    follow_topic: str = "/ssp/follow"          # std_msgs/String, JSON: the command, the goal, and why the command is zero if it is
    base_frame: str = "base_link"              # the body centre on the floor: TF map -> base_link, for RViz
    initialpose_topic: str = "/initialpose"    # geometry_msgs/PoseWithCovarianceStamped: RViz's "2D Pose Estimate"
    goal_topic: str = "/goal_pose"             # geometry_msgs/PoseStamped: RViz's "2D Goal Pose"
    map_topic: str = "/map"                    # nav_msgs/OccupancyGrid, transient local
    plan_topic: str = "/ssp/plan"              # nav_msgs/Path: the way to the clicked goal
    scan_map_topic: str = "/ssp/scan_map"      # sensor_msgs/PointCloud2: the scan in the map frame, 2 Hz at most
    goal_state_topic: str = "/ssp/goal"        # std_msgs/String, JSON: every clicked goal, accepted or refused, and why
    command_topic: str | None = None           # the robot's geometry_msgs/Twist topic. EMPTY ON PURPOSE: see command_topic()
    command_rate_hz: float = 20.0              # how often a command is published. CONFIRM what the robot expects
    max_vx: float = 0.6                        # the hard limits the supervisor allows for the base, m/s and rad/s;
    max_vy: float = 0.3                        # the follower uses half of them (ssp/follow.py). CONFIRM: these are
    max_wz: float = 1.0                        # the defaults of ssp/interfaces.SpeedLimits, not the supervisor's numbers

    @property
    def limits(self) -> SpeedLimits:
        return SpeedLimits(self.max_vx, self.max_vy, self.max_wz)


def command_topic(config: RosConfig, armed: bool) -> str:
    """Where the follower's commands are published. Not armed: the dry-run topic, always.
    Armed: the topic named in the configuration, and an error if none is named, so that a
    forgotten setting can never end in commands on a guessed topic."""
    if not armed:
        return DRY_TOPIC
    if not config.command_topic or not str(config.command_topic).strip():
        raise NotArmed("--arm needs the robot's velocity command topic (geometry_msgs/Twist): set ros.command_topic in the "
                       "settings file. Nothing was started.")
    if str(config.command_topic).strip() == DRY_TOPIC:
        raise NotArmed(f"ros.command_topic is the dry-run topic {DRY_TOPIC}: that is not a robot. Nothing was started.")
    return str(config.command_topic).strip()


def scan_points(cloud: np.ndarray, header_stamp: float) -> tuple[np.ndarray, np.ndarray]:
    """A structured point cloud (ssp.bagio.cloud_array of a PointCloud2) -> points (N, 3) in the
    LiDAR frame and the absolute time of each. The time field is `timestamp` in the organisers'
    bag (float64, absolute seconds); `time` or `t` are taken as seconds from the header stamp.
    Without any, all points get the header stamp and the scan cannot be unbent."""
    xyz = np.column_stack([cloud["x"], cloud["y"], cloud["z"]]).astype(np.float64)
    names = cloud.dtype.names or ()
    if "timestamp" in names:
        t = cloud["timestamp"].astype(np.float64)
    else:
        relative = next((n for n in ("time", "t") if n in names), None)
        t = header_stamp + cloud[relative].astype(np.float64) if relative else np.full(len(xyz), header_stamp)
    ok = np.isfinite(xyz).all(axis=1) & np.isfinite(t)
    return xyz[ok], t[ok]


class LocalizeCore:
    def __init__(self, map_dir: str | Path, settings: dict | None = None):
        settings = settings if settings is not None else navconfig.load()
        self.built = mapping.Map.load(map_dir)
        self.imu = ImuTrack(keep_s=60.0)
        self.start = settings["localisation"]["start_pose"]
        self.geometry = navconfig.section(settings, "robot", mission.Geometry)
        self.localizer = localize.Localizer.from_map(self.built, localize.start_pose(self.start, self.built), self.imu)

    def set_initial_pose(self, x: float, y: float, yaw: float) -> list[float]:
        """Start again from a pose somebody clicked: the BODY CENTRE in the map (RViz's "2D Pose
        Estimate" is given in the fixed frame, map). The localiser forgets its last pose and takes
        this as its guess; as at start-up the first fix corrects a guess that is off by up to
        0.5 m and 20 deg and refuses a worse one. Returns the LiDAR's x, y, yaw in degrees."""
        f = self.geometry.lidar_forward_m
        self.start = [round(x + f * math.cos(yaw), 3), round(y + f * math.sin(yaw), 3), round(math.degrees(yaw), 2)]
        self.localizer = localize.Localizer(self.localizer.matcher, localize.start_pose(self.start, self.built), self.imu, self.localizer.limits)
        return self.start

    def base_pose(self, fix: localize.Fix) -> tuple[float, float, float]:
        """The body centre (x, y, yaw) of a fix, which is the LiDAR's."""
        f = self.geometry.lidar_forward_m
        return fix.x - f * math.cos(fix.yaw), fix.y - f * math.sin(fix.yaw), fix.yaw

    def on_imu(self, stamp: float, orientation, angular_velocity, acceleration) -> None:
        self.imu.add(stamp, orientation, angular_velocity, acceleration)

    def on_scan(self, xyz: np.ndarray, t: np.ndarray) -> localize.Fix:
        return self.localizer.update(xyz, t)

    @staticmethod
    def state(fix: localize.Fix) -> dict:
        """One line for the state topic and the log."""
        number = lambda v: None if not math.isfinite(v) else round(float(v), 4)
        return {"stamp": round(fix.stamp, 6), "valid": bool(fix.valid), "why": fix.why, "x": round(fix.x, 4), "y": round(fix.y, 4),
                "yaw": round(fix.yaw, 5), "inlier_share": number(fix.inlier_share), "mean_residual_m": number(fix.mean_residual_m),
                "runtime_ms": round(fix.runtime_ms, 2), "searching": bool(fix.searching), "age_s": number(fix.age_s),
                "rotation_from": fix.rotation_from}


def check_follower_within_bridge(ros: RosConfig, bridge) -> str | None:
    """None if the follower's speed limits (ros.max_*) are at most the bridge's caps
    (unitree.max_*, ros/unitree_adapter.BridgeConfig); otherwise what is wrong. The bridge
    clips anyway, but a follower that plans for a speed the bridge cuts would arrive late at
    every goal and turn wider than it thinks."""
    over = [f"ros.{k} = {getattr(ros, k):.2f} is above unitree.{k} = {getattr(bridge, k):.2f}"
            for k in ("max_vx", "max_vy", "max_wz") if getattr(ros, k) > getattr(bridge, k) + 1e-9]
    return "; ".join(over) or None


MAX_GOAL_M = 6.0            # a clicked goal further away than this is refused. CONFIRM
SCAN_MAP_POINTS = 4000      # points of the scan shown in RViz


def occupancy(grid) -> tuple[int, int, float, tuple[float, float], list[int]]:
    """An ssp.gridmap.GridMap as nav_msgs/OccupancyGrid wants it: width (cells along x), height
    (along y), cell size, the map coordinates of the corner of cell (0, 0), and the cells row by
    row (y outer, x inner): -1 unknown, 0 free, 100 occupied."""
    from ssp import gridmap
    cells = np.full(grid.cells.shape, -1, np.int8)
    cells[grid.cells == gridmap.FREE] = 0
    cells[grid.cells == gridmap.OCCUPIED] = 100
    return grid.cells.shape[0], grid.cells.shape[1], float(grid.cell_m), (float(grid.origin[0]), float(grid.origin[1])), cells.T.flatten().tolist()


def scan_in_map(xyz: np.ndarray, pose: np.ndarray, limit: int = SCAN_MAP_POINTS) -> np.ndarray:
    """The points of a scan (LiDAR frame) in the map frame, thinned to `limit`: (N, 3) float32."""
    step = max(1, -(-len(xyz) // limit))            # rounded up: never more than `limit` points
    return (xyz[::step] @ pose[:3, :3].T + pose[:3, 3]).astype(np.float32)


class FollowCore:
    """The taught route of a map, waypoint after waypoint, as velocity commands."""

    OBSTACLE_PATIENCE_S = 5.0            # as in ssp/mission.py: then the waypoint is skipped. CONFIRM

    def __init__(self, map_dir: str | Path, settings: dict | None = None, limits: SpeedLimits | None = None,
                 ahead_m: float | None = None, click: bool = False):
        """ahead_m: instead of the taught route, ONE goal this far straight ahead of where the
        robot is when its first valid pose arrives (the first test on a robot). The way there is
        planned on the map's grid (ssp/planner.py); without a plan the route stays empty and the
        command stays zero, with the planner's reason."""
        settings = settings if settings is not None else navconfig.load()
        self.built = mapping.Map.load(map_dir)
        self.ahead_m, self.plan_why = ahead_m, ""
        self.planner_config = navconfig.section(settings, "planner", planner.PlannerConfig)
        self.geometry = navconfig.section(settings, "robot", mission.Geometry)
        mission_cfg = navconfig.section(settings, "mission", mission.MissionConfig)
        self.follower = follow.Follower(navconfig.section(settings, "follower", follow.FollowerConfig), limits, self.built.lidar_height_m)
        self.route = mission.teach_waypoints(mission.centre_path(self.built.path, self.geometry),
                                             mission_cfg.waypoint_every_m, mission_cfg.waypoint_every_deg)
        if ahead_m is not None:
            self.route, self.plan_why = [], "waiting for the first valid pose to plan from"
        self.click = click                               # goals come from set_goal (RViz): no goal, no motion
        self.plan_points: list[tuple[float, float]] = [] # the plan as it is shown: from the robot to the goal
        if click:
            self.ahead_m, self.route, self.plan_why = None, [], "no goal yet"
        self.index = 0                                   # the waypoint being walked to
        self.goals: list[follow.Goal] = []               # what is left to do for it
        self.pose: tuple[float, float, float] | None = None      # body centre, map frame: the last valid pose
        self.pose_stamp: float | None = None
        self.valid, self.why = False, "no pose yet"
        self.scan: np.ndarray | None = None
        self.scan_stamp: float | None = None
        self.reached = 0
        self.events: list[dict] = []                     # every stop and every waypoint that was skipped
        self._stop, self._blocked_since = "", None

    @property
    def finished(self) -> bool:
        return self.index >= len(self.route)

    def on_pose(self, stamp: float, x: float, y: float, yaw: float, valid: bool = True, why: str = "") -> None:
        """The LiDAR's pose in the map, as the localiser gives it."""
        self.valid, self.why = bool(valid), why
        if valid:
            f = self.geometry.lidar_forward_m
            self.pose, self.pose_stamp = (x - f * math.cos(yaw), y - f * math.sin(yaw), yaw), stamp
            if self.ahead_m is not None and not self.route and self.index == 0 and self.plan_why.startswith("waiting"):
                self.plan_ahead()

    def set_goal(self, x: float, y: float, yaw: float | None, now: float) -> tuple[bool, str]:
        """A clicked goal (body centre, map frame). -> (accepted, what was done or why not).

        Refused, in this order: no valid pose to plan from; further than MAX_GOAL_M from the
        robot; not in a free cell of the map (occupied, never seen, or outside it); no way there
        that keeps the robot's half width plus margin away from everything (ssp/planner.py).
        A goal in a free cell that is too near a wall is moved to the nearest place the robot can
        stand, at most the planner's goal_snap_m away, and the answer says so.
        A new goal replaces the old one, also when it is refused: after a click that could not be
        obeyed the robot stands, it does not go on to a goal the operator has just given up."""
        from ssp import gridmap
        self.route, self.goals, self.index, self._blocked_since, self.plan_points = [], [], 0, None, []

        def refuse(why: str) -> tuple[bool, str]:
            self.plan_why = f"goal ({x:.2f}, {y:.2f}) refused: {why}. No goal: the robot stands"
            self.events.append({"t": round(now, 3), "kind": "goal refused", "detail": self.plan_why})
            return False, self.plan_why

        if self.pose is None or not self.valid:
            return refuse(f"no valid pose to plan from ({self.why or 'no pose yet'})")
        far = math.hypot(x - self.pose[0], y - self.pose[1])
        if far > MAX_GOAL_M:
            return refuse(f"{far:.1f} m away, at most {MAX_GOAL_M:.0f} m")
        grid = self.built.grid
        i, j = grid.index(x, y)
        if not (0 <= i < grid.cells.shape[0] and 0 <= j < grid.cells.shape[1]):
            return refuse("outside the map")
        if grid.cells[i, j] != gridmap.FREE:
            return refuse("not in a free map cell: " + ("an obstacle" if grid.cells[i, j] == gridmap.OCCUPIED else "never seen while mapping"))
        plan = planner.Planner(grid, self.planner_config).plan(self.pose[:2], (x, y))
        if not plan.ok:
            return refuse(f"no way there: {plan.why}")
        points = plan.waypoints[1:] or [plan.goal]
        before = [self.pose[:2]] + points[:-1]
        self.route = [(px, py, math.atan2(py - by, px - bx) if math.hypot(px - bx, py - by) > 1e-6 else self.pose[2])
                      for (px, py), (bx, by) in zip(points, before)]
        if yaw is not None:
            self.route[-1] = (self.route[-1][0], self.route[-1][1], yaw)          # arrive facing the way the arrow was drawn
        self.plan_points = [tuple(self.pose[:2])] + [tuple(p) for p in points]
        self.plan_why = (f"goal ({x:.2f}, {y:.2f}) accepted: {len(self.route)} waypoint(s), {plan.length_m:.2f} m"
                         + (f"; moved by {plan.goal_moved_m:.2f} m to where the robot can stand" if plan.goal_moved_m else ""))
        self.events.append({"t": round(now, 3), "kind": "goal", "detail": self.plan_why})
        return True, self.plan_why

    def plan_ahead(self) -> None:
        """The route to the one goal `ahead_m` straight ahead of the body centre, planned once."""
        x, y, yaw = self.pose
        goal = (x + self.ahead_m * math.cos(yaw), y + self.ahead_m * math.sin(yaw))
        plan = planner.Planner(self.built.grid, self.planner_config).plan((x, y), goal)
        if not plan.ok:
            self.plan_why = f"no way to the point {self.ahead_m:.1f} m ahead ({goal[0]:.2f}, {goal[1]:.2f}): {plan.why}"
            self.events.append({"t": round(self.pose_stamp, 3), "kind": "no plan", "detail": self.plan_why})
            return
        points = plan.waypoints[1:] or [plan.goal]
        before = [(x, y)] + points[:-1]
        self.route = [(px, py, math.atan2(py - by, px - bx) if math.hypot(px - bx, py - by) > 1e-6 else yaw)
                      for (px, py), (bx, by) in zip(points, before)]
        self.plan_why = (f"{len(self.route)} waypoint(s), {plan.length_m:.2f} m"
                         + (f"; the goal was moved by {plan.goal_moved_m:.2f} m to a free place" if plan.goal_moved_m else ""))
        self.events.append({"t": round(self.pose_stamp, 3), "kind": "plan", "detail": self.plan_why})

    def on_scan(self, stamp: float, xyz: np.ndarray) -> None:
        """The latest LiDAR revolution, points in the LiDAR frame, and the time of its last point."""
        self.scan, self.scan_stamp = xyz, stamp

    def goal(self) -> follow.Goal | None:
        if self.finished or self.pose is None:
            return None
        if not self.goals:
            self.goals = mission.waypoint_goals(self.pose, self.route[self.index], self.follower.config)
        return self.goals[0]

    def _next_waypoint(self, now: float, skipped: str = "") -> None:
        if skipped:
            self.events.append({"t": round(now, 3), "kind": "waypoint skipped", "detail": f"waypoint {self.index + 1} of {len(self.route)}: {skipped}"})
        else:
            self.reached += 1
        self.index, self.goals, self._blocked_since = self.index + 1, [], None

    def tick(self, now: float) -> follow.Command:
        """One command. `now`: the clock the pose and scan stamps are on."""
        if self.pose is None:                            # nothing to steer by yet: say that, not "no goal"
            return follow.Command(stop=follow.INVALID, detail=f"localisation INVALID: {self.why or 'no pose yet'}")
        goal = self.goal()
        cmd = self.follower.step(now, self.pose, self.pose_stamp, self.valid, goal, self.scan, self.scan_stamp, self.why)
        if self.finished:
            cmd.detail = ("the goal is reached" if self.click and self.route else
                          "the route is finished" if (self.route or self.ahead_m is None) and not self.click else self.plan_why)
        stop = cmd.stop if cmd.stop not in ("", follow.ARRIVED, follow.NO_GOAL) else ""
        if stop != self._stop:
            if stop:
                self.events.append({"t": round(now, 3), "kind": stop, "detail": cmd.detail})
            self._stop = stop
        if cmd.arrived:
            self.goals.pop(0)
            if not self.goals:
                self._next_waypoint(now)
        elif cmd.stop == follow.HELD:
            self._next_waypoint(now, cmd.detail)
        elif cmd.stop == follow.OBSTACLE:
            self._blocked_since = now if self._blocked_since is None else self._blocked_since
            if now - self._blocked_since > self.OBSTACLE_PATIENCE_S:
                self._next_waypoint(now, f"in the way for {self.OBSTACLE_PATIENCE_S:.0f} s: {cmd.detail}")
        else:
            self._blocked_since = None
        return cmd

    def state(self, now: float, cmd: follow.Command, published: tuple[float, float, float], armed: bool) -> dict:
        """One line for the follow topic and the log."""
        goal = self.goals[0] if self.goals else None
        number = lambda v: None if v is None or not math.isfinite(v) else round(float(v), 3)
        return {"t": round(now, 3), "armed": armed, "vx": round(published[0], 3), "vy": round(published[1], 3), "wz": round(published[2], 3),
                "stop": cmd.stop, "detail": cmd.detail or cmd.held or cmd.slowed, "waypoint": min(self.index + 1, len(self.route)), "of": len(self.route),
                "goal": None if goal is None else [round(goal.x, 3), round(goal.y, 3), number(goal.yaw)],
                "distance_m": number(cmd.distance_m), "yaw_error_deg": number(cmd.yaw_error_deg), "zone_points": cmd.zone_points}
