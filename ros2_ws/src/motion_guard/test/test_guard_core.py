"""Unit tests for the safety rules. Run: python3 -m pytest test/ (no ROS needed, only numpy)."""
import math

import pytest

from motion_guard.guard_core import (Distances, GuardConfig, Inputs, MotionGuard,
                                     tilt_from_quaternion, Velocity, zone_factor)

NOW = 100.0
FREE = Distances()  # nothing around


def healthy(cmd="forward", distances=FREE, **changes):
    """Inputs of a robot in good shape that was just asked to walk forward at 0.5 m/s."""
    if cmd == "forward":
        cmd = Velocity(0.5, 0.0, 0.0)
    inputs = Inputs(now=NOW, cmd=cmd, cmd_time=NOW, distances=distances, cloud_time=NOW,
                    tilt_deg=2.0, state_time=NOW, battery_pct=80, max_motor_temp_c=40)
    for key, value in changes.items():
        setattr(inputs, key, value)
    return inputs


def run(inputs):
    """One guard cycle, with the soft start out of the way (huge max_accel, last run 1 s ago)."""
    guard = MotionGuard(GuardConfig(max_accel=100.0))
    guard.last_time = inputs.now - 1.0
    return guard.step(inputs)


# ---------- all good ----------

def test_free_path_passes_command_through():
    decision = run(healthy())
    assert decision.level == "OK"
    assert decision.cmd == Velocity(0.5, 0.0, 0.0)


def test_speed_is_clamped_to_limits():
    decision = run(healthy(cmd=Velocity(3.0, -2.0, 5.0)))
    assert decision.cmd == Velocity(0.6, -0.3, 0.8)


def test_no_command_means_idle_and_zero():
    decision = run(healthy(cmd=None, cmd_time=None))
    assert decision.level == "IDLE"
    assert decision.cmd.is_zero()


# ---------- hard stops ----------

@pytest.mark.parametrize("changes, reason", [
    ({"estop": True}, "ESTOP"),
    ({"tilt_deg": 35.0}, "TILT"),
    ({"battery_pct": 5}, "BATTERY_CRITICAL"),
    ({"max_motor_temp_c": 90}, "MOTOR_TOO_HOT"),
    ({"cloud_time": NOW - 2.0}, "NO_LIDAR"),         # lidar went silent
    ({"distances": None, "cloud_time": None}, "NO_LIDAR"),
    ({"state_time": NOW - 2.0}, "NO_ROBOT_STATE"),   # IMU went silent
    ({"cmd_time": NOW - 2.0, "estop": True}, "ESTOP"),
])
def test_hard_stops(changes, reason):
    decision = run(healthy(**changes))
    assert decision.level == "STOP"
    assert decision.cmd.is_zero()
    assert any(r.startswith(reason) for r in decision.reasons)


def test_stale_command_stops_robot():
    # Navigation crashed 2 s ago while asking for full speed: we must not keep walking.
    decision = run(healthy(cmd_time=NOW - 2.0))
    assert decision.cmd.is_zero()


# ---------- obstacles ----------

def test_wall_inside_stop_zone_blocks_forward():
    decision = run(healthy(distances=Distances(front=0.30)))
    assert decision.level == "STOP"
    assert decision.cmd.x == 0.0
    assert "OBSTACLE_FRONT 0.30m" in decision.reasons


def test_wall_in_slow_zone_caps_speed():
    # Halfway between stop (0.45) and slow (1.20): cap halfway between 0.1 and 0.6 m/s.
    decision = run(healthy(distances=Distances(front=0.825)))
    assert decision.level == "SLOW"
    assert decision.cmd.x == pytest.approx(0.35)


def test_slow_command_near_wall_is_not_slowed_further():
    # Navigation already approaches the ladder slowly: no reason to slow it down even more.
    decision = run(healthy(cmd=Velocity(0.1, 0.0, 0.0), distances=Distances(front=0.6)))
    assert decision.level == "OK"
    assert decision.cmd.x == pytest.approx(0.1)


def test_robot_reaches_the_stop_line():
    # 1 cm before the stop line the robot still moves at approach speed, so it gets there.
    decision = run(healthy(distances=Distances(front=0.46)))
    assert decision.cmd.x == pytest.approx(0.1, abs=0.01)


def test_backing_away_from_wall_is_allowed():
    decision = run(healthy(cmd=Velocity(-0.4, 0.0, 0.0), distances=Distances(front=0.10)))
    assert decision.cmd.x == pytest.approx(-0.4)


def test_obstacle_behind_only_blocks_reverse():
    decision = run(healthy(cmd=Velocity(-0.4, 0.0, 0.0), distances=Distances(back=0.2)))
    assert decision.cmd.x == 0.0


def test_side_obstacle_blocks_sideways_step_towards_it():
    decision = run(healthy(cmd=Velocity(0.0, 0.3, 0.0), distances=Distances(left=0.2)))
    assert decision.cmd.y == 0.0
    decision = run(healthy(cmd=Velocity(0.0, -0.3, 0.0), distances=Distances(left=0.2)))
    assert decision.cmd.y == pytest.approx(-0.3)


def test_turning_blocked_when_something_touches_the_body():
    decision = run(healthy(cmd=Velocity(0.0, 0.0, 0.5), distances=Distances(right=0.1)))
    assert decision.cmd.wz == 0.0


def test_turning_blocked_with_a_wall_close_beside_the_body():
    # Wall 0.25 m beside the flank: turning on the spot, the corners (sweeping ~0.40 m beyond the
    # sides) would hit it. Seen in Oguz's simulator next to columns.
    decision = run(healthy(cmd=Velocity(0.0, 0.0, 0.5), distances=Distances(left=0.25)))
    assert decision.cmd.wz == 0.0


def test_wall_ahead_at_the_stop_line_does_not_block_turning():
    # Stopped 0.44 m before a wall: the corners pass only 5 cm beyond the front edge, so the robot
    # must be able to turn away. Blocking this left the robot stuck for good (seen in simulation).
    decision = run(healthy(cmd=Velocity(0.0, 0.0, 0.5), distances=Distances(front=0.44)))
    assert decision.cmd.wz == pytest.approx(0.5)


def test_turning_allowed_in_front_of_a_ladder():
    # Robot stopped 0.45 m in front of a ladder to take photos: it must be able to turn away.
    decision = run(healthy(cmd=Velocity(0.0, 0.0, 0.5), distances=Distances(front=0.45)))
    assert decision.cmd.wz > 0.4  # a bit slower (corners sweep wider), but it still turns


# ---------- slow-downs ----------

def test_person_nearby_slows_down():
    decision = run(healthy(person_detected=True))
    assert decision.level == "SLOW"
    assert decision.cmd.x == pytest.approx(0.5 * 0.3)


def test_low_battery_halves_speed():
    decision = run(healthy(battery_pct=15))
    assert decision.cmd.x == pytest.approx(0.25)


def test_unknown_battery_is_not_an_error():
    # The simulator does not report the battery: that must not block testing.
    assert run(healthy(battery_pct=None)).level == "OK"


# ---------- soft start ----------

def test_soft_start_limits_acceleration():
    guard = MotionGuard(GuardConfig(max_accel=0.8))
    guard.step(healthy(cmd=Velocity(), now=NOW - 0.05))  # standing still
    decision = guard.step(healthy(cmd=Velocity(0.6, 0.0, 0.0)))
    assert decision.cmd.x == pytest.approx(0.8 * 0.05)  # 0.04 m/s after 50 ms


def test_stop_is_immediate_even_with_soft_start():
    guard = MotionGuard(GuardConfig(max_accel=0.8))
    guard.last_out, guard.last_time = Velocity(0.6, 0.0, 0.0), NOW - 0.05
    decision = guard.step(healthy(estop=True))
    assert decision.cmd.is_zero()


# ---------- helpers ----------

def test_zone_factor():
    assert zone_factor(0.2, 0.45, 1.2) == 0.0
    assert zone_factor(5.0, 0.45, 1.2) == 1.0
    assert zone_factor(math.inf, 0.45, 1.2) == 1.0


def test_tilt_from_quaternion():
    assert tilt_from_quaternion(1.0, 0.0, 0.0, 0.0) == pytest.approx(0.0)
    # 30 deg roll: w = cos(15 deg), x = sin(15 deg)
    w, x = math.cos(math.radians(15)), math.sin(math.radians(15))
    assert tilt_from_quaternion(w, x, 0.0, 0.0) == pytest.approx(30.0)
    # Pure yaw (turning on the spot) is not a tilt.
    assert tilt_from_quaternion(w, 0.0, 0.0, x) == pytest.approx(0.0)
