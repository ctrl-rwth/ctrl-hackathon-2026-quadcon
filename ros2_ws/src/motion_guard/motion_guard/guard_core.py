"""Safety decision logic for the robot's motion. Plain Python, no ROS.

Keeping the rules here (and not in the ROS node) means we can unit test every rule
on a laptop in milliseconds, without a robot or a simulator.

Golden rule: when in doubt, stop. Missing or old data can only make the robot
slower or stop it, never faster.
"""
from dataclasses import dataclass, field
import math


@dataclass
class Velocity:
    """Body velocity command. x forward (m/s), y left (m/s), wz turn left (rad/s)."""

    x: float = 0.0
    y: float = 0.0
    wz: float = 0.0

    def is_zero(self) -> bool:
        return self.x == 0.0 and self.y == 0.0 and self.wz == 0.0


@dataclass
class Distances:
    """Free distance (m) between the robot's body edge and the closest obstacle."""

    front: float = math.inf
    back: float = math.inf
    left: float = math.inf
    right: float = math.inf
    # Room (m) between the circle the body's corners sweep when turning on the spot and the
    # closest obstacle. None = unknown: then it is estimated from the four sides (more cautious).
    turn: float | None = None

    def closest(self) -> float:
        return min(self.front, self.back, self.left, self.right)


@dataclass
class GuardConfig:
    """All thresholds in one place. Defaults are conservative for a first run on the B2."""

    # Speed limits (the B2 can go much faster; an inspection does not need it).
    max_vx: float = 0.6          # m/s forward and backward
    max_vy: float = 0.3          # m/s sideways
    max_wz: float = 0.8          # rad/s turning
    max_accel: float = 0.8       # m/s^2 and rad/s^2, only when speeding up

    # Obstacle zones, measured from the body edge in the direction of travel.
    stop_distance: float = 0.45  # closer than this: no motion towards the obstacle
    slow_distance: float = 1.20  # between stop and slow: the allowed speed goes down linearly...
    approach_speed: float = 0.10  # ...to this speed (m/s) just before the stop line
    # Turning on the spot: the body's corners sweep a circle. They reach only a few cm beyond the
    # front and back edges, but about 0.40 m beyond the sides (1.2 x 0.5 m body). The room left
    # after that sweep must be at least turn_stop_distance, and turning slows below turn_slow.
    turn_end_reach: float = 0.05   # m the corners reach beyond the front/back edge
    turn_side_reach: float = 0.40  # m the corners reach beyond the side edges
    turn_stop_distance: float = 0.05
    turn_slow_distance: float = 0.25

    # Data must be fresh, otherwise we are driving blind.
    cmd_timeout: float = 0.5     # s without a navigation command -> stop
    cloud_timeout: float = 0.5   # s without a lidar cloud -> stop
    state_timeout: float = 0.5   # s without robot state (IMU) -> stop

    # Robot health.
    max_tilt_deg: float = 20.0   # body roll/pitch above this -> stop
    battery_low_pct: int = 20    # below: half speed
    battery_critical_pct: int = 10  # below: stop
    motor_hot_c: int = 70        # any leg motor above: half speed
    motor_critical_c: int = 85   # any leg motor above: stop

    # People around: the camera team tells us when a person is visible.
    person_speed_factor: float = 0.3


@dataclass
class Inputs:
    """Latest data seen by the node. Times are in seconds, None means 'never received'."""

    now: float
    cmd: Velocity | None = None
    cmd_time: float | None = None
    distances: Distances | None = None
    cloud_time: float | None = None
    tilt_deg: float | None = None
    state_time: float | None = None
    battery_pct: int | None = None     # None = unknown (e.g. in the simulator)
    max_motor_temp_c: int | None = None
    estop: bool = False
    person_detected: bool = False


@dataclass
class Decision:
    """What the guard lets through, and why."""

    cmd: Velocity
    level: str                    # "OK", "SLOW", "STOP" or "IDLE" (no command)
    reasons: list = field(default_factory=list)


def speed_cap(distance: float, stop: float, slow: float, v_min: float, v_max: float) -> float:
    """Highest speed allowed towards an obstacle at this distance.

    0 inside the stop zone, v_max when far away, and from v_min (at the stop line) up to v_max
    in between. Because it never drops below v_min before the line, the robot really reaches
    the stop line (to photograph a ladder label) instead of creeping forever.
    """
    if distance <= stop:
        return 0.0
    if distance >= slow:
        return v_max
    return v_min + (v_max - v_min) * (distance - stop) / (slow - stop)


def turn_room(d: Distances, c: GuardConfig) -> float:
    """Clearance (m) left after the corners sweep round while turning on the spot."""
    if d.turn is not None:
        return d.turn  # measured on the point cloud: exact
    return min(d.front - c.turn_end_reach, d.back - c.turn_end_reach,
               d.left - c.turn_side_reach, d.right - c.turn_side_reach)


def zone_factor(distance: float, stop: float, slow: float) -> float:
    """1.0 when far away, 0.0 inside the stop zone, linear in between."""
    if distance <= stop:
        return 0.0
    if distance >= slow:
        return 1.0
    return (distance - stop) / (slow - stop)


def clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def ramp(previous: float, target: float, max_step: float) -> float:
    """Limit how fast a speed grows. Slowing down is always allowed at once."""
    if previous * target < 0.0:
        return 0.0  # direction change: stop first, speed up next cycle
    if abs(target) <= abs(previous):
        return target
    return previous + clamp(target - previous, max_step)


def is_fresh(stamp: float | None, now: float, timeout: float) -> bool:
    return stamp is not None and (now - stamp) <= timeout


def tilt_from_quaternion(w: float, x: float, y: float, z: float) -> float:
    """Angle (deg) between the body's up axis and the world's up axis.

    0 deg = standing level, 90 deg = lying on its side. Yaw does not matter.
    """
    cos_tilt = 1.0 - 2.0 * (x * x + y * y)
    cos_tilt = max(-1.0, min(1.0, cos_tilt))
    return math.degrees(math.acos(cos_tilt))


class MotionGuard:
    """Turns the navigation command into a safe command, once per control cycle."""

    def __init__(self, config: GuardConfig):
        self.config = config
        self.last_out = Velocity()
        self.last_time = None

    def step(self, inputs: Inputs) -> Decision:
        decision = self._decide(inputs)
        decision.cmd = self._smooth(decision.cmd, inputs.now)
        self.last_out = decision.cmd
        return decision

    def _decide(self, inputs: Inputs) -> Decision:
        c = self.config
        now = inputs.now

        # 1. Hard stops: any of these means "do not move at all".
        stops = []
        if inputs.estop:
            stops.append("ESTOP")
        if not is_fresh(inputs.state_time, now, c.state_timeout):
            stops.append("NO_ROBOT_STATE")
        elif inputs.tilt_deg is not None and inputs.tilt_deg > c.max_tilt_deg:
            stops.append(f"TILT {inputs.tilt_deg:.0f}deg")
        if inputs.battery_pct is not None and inputs.battery_pct < c.battery_critical_pct:
            stops.append(f"BATTERY_CRITICAL {inputs.battery_pct}%")
        temp = inputs.max_motor_temp_c
        if temp is not None and temp > c.motor_critical_c:
            stops.append(f"MOTOR_TOO_HOT {temp}C")
        if not is_fresh(inputs.cloud_time, now, c.cloud_timeout) or inputs.distances is None:
            stops.append("NO_LIDAR")
        if not is_fresh(inputs.cmd_time, now, c.cmd_timeout) or inputs.cmd is None:
            stops.append("NO_COMMAND")
        if stops == ["NO_COMMAND"]:
            return Decision(Velocity(), "IDLE", stops)  # all good, nobody asks us to move
        if stops:
            return Decision(Velocity(), "STOP", stops)

        # 2. Speed limits.
        cmd = Velocity(clamp(inputs.cmd.x, c.max_vx),
                       clamp(inputs.cmd.y, c.max_vy),
                       clamp(inputs.cmd.wz, c.max_wz))
        reasons = []

        # 3. Global slow-downs (we keep the strongest one).
        factor = 1.0
        if inputs.battery_pct is not None and inputs.battery_pct < c.battery_low_pct:
            factor = min(factor, 0.5)
            reasons.append(f"BATTERY_LOW {inputs.battery_pct}%")
        if temp is not None and temp > c.motor_hot_c:
            factor = min(factor, 0.5)
            reasons.append(f"MOTOR_HOT {temp}C")
        if inputs.person_detected:
            factor = min(factor, c.person_speed_factor)
            reasons.append("PERSON_NEARBY")
        cmd = Velocity(cmd.x * factor, cmd.y * factor, cmd.wz * factor)

        # 4. Obstacles: only the part of the motion that goes TOWARDS an obstacle is reduced.
        #    Moving away from a wall is always allowed.
        d = inputs.distances
        cmd.x, why = self._limit_axis(cmd.x, d.front, d.back, "FRONT", "BACK", c.max_vx)
        reasons += why
        cmd.y, why = self._limit_axis(cmd.y, d.left, d.right, "LEFT", "RIGHT", c.max_vy)
        reasons += why
        if cmd.wz != 0.0:
            room = turn_room(d, c)
            turn = zone_factor(room, c.turn_stop_distance, c.turn_slow_distance)
            if turn < 1.0:
                cmd.wz *= turn
                reasons.append(f"TURN_LIMITED {room:.2f}m")

        if cmd.is_zero() and not inputs.cmd.is_zero():
            return Decision(cmd, "STOP", reasons)
        return Decision(cmd, "SLOW" if reasons else "OK", reasons)

    def _limit_axis(self, speed, dist_plus, dist_minus, name_plus, name_minus, v_max):
        """Cap one axis by the free distance on the side we are moving towards."""
        c = self.config
        if speed > 0.0:
            dist, name = dist_plus, name_plus
        elif speed < 0.0:
            dist, name = dist_minus, name_minus
        else:
            return 0.0, []
        cap = speed_cap(dist, c.stop_distance, c.slow_distance, min(c.approach_speed, v_max), v_max)
        if abs(speed) <= cap:
            return speed, []  # already slow enough for this distance
        return math.copysign(cap, speed), [f"OBSTACLE_{name} {dist:.2f}m"]

    def _smooth(self, target: Velocity, now: float) -> Velocity:
        """Soft start: speeds grow by at most max_accel per second. Stops are immediate."""
        dt = 0.0 if self.last_time is None else max(0.0, now - self.last_time)
        self.last_time = now
        step = self.config.max_accel * dt
        prev = self.last_out
        return Velocity(ramp(prev.x, target.x, step),
                        ramp(prev.y, target.y, step),
                        ramp(prev.wz, target.wz, step))
