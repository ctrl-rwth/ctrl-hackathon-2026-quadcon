"""The bridge to the Unitree B2 without a robot: a fake subscriber on the request topic sees
every request the adapter publishes. The last tests start the real nodes (shadow mode, read-only
preflight) if ROS is on this machine; they need no Unitree package and can send nothing."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from ros.unitree_adapter import (API_MOVE, API_STOP_MOVE, BridgeConfig, UnitreeMoveAdapter, analyse_nudge, fill_request,
                                 move_parameter, preflight_report)

ROOT = Path(__file__).resolve().parent.parent


class FakeRobot:
    """Stands for the subscriber on /api/sport/request: keeps every request as a message."""

    def __init__(self):
        self.requests = []

    def __call__(self, api_id, parameter):
        msg = SimpleNamespace(header=SimpleNamespace(identity=SimpleNamespace(id=0, api_id=0)), parameter="", binary=[])
        self.requests.append(fill_request(msg, api_id, parameter))

    @property
    def ids(self):
        return [m.header.identity.api_id for m in self.requests]


def bridge(enabled=True, **config):
    clock = SimpleNamespace(t=100.0)
    robot = FakeRobot()
    return UnitreeMoveAdapter(BridgeConfig(**config), robot, enabled, clock=lambda: clock.t), robot, clock


def test_a_move_is_api_id_1008_with_exactly_the_three_numbers_as_json():
    adapter, robot, _ = bridge()
    adapter.on_twist(0.1, -0.05, 0.2)
    assert adapter.tick() == (1008, '{"x": 0.1, "y": -0.05, "z": 0.2}')
    msg = robot.requests[0]
    assert msg.header.identity.api_id == 1008 and json.loads(msg.parameter) == {"x": 0.1, "y": -0.05, "z": 0.2}
    assert list(json.loads(msg.parameter)) == ["x", "y", "z"] and API_MOVE == 1008 and API_STOP_MOVE == 1003


def test_commands_are_clipped_to_the_caps_and_the_caps_cannot_be_set_high():
    adapter, robot, _ = bridge()
    adapter.on_twist(5.0, -5.0, 9.0)
    adapter.tick()
    assert json.loads(robot.requests[0].parameter) == {"x": 0.2, "y": -0.2, "z": 0.3}
    with pytest.raises(ValueError, match="at most 1.0 m/s"):
        BridgeConfig(max_vx=2.0)
    with pytest.raises(ValueError):
        BridgeConfig(max_wz=3.0)
    adapter.on_twist(float("nan"), 0.1, 0.0)                    # not a number is a stop, not a command
    assert adapter.tick()[0] == API_STOP_MOVE


def test_a_command_older_than_the_timeout_is_answered_with_stopmove_then_silence():
    adapter, robot, clock = bridge()
    assert adapter.tick() is None and robot.requests == []      # before the first command nothing is sent at all
    adapter.on_twist(0.2, 0.0, 0.0)
    for _ in range(6):                                          # 0.3 s at 20 Hz: still fresh at exactly the timeout
        assert adapter.tick()[0] == API_MOVE
        clock.t += 0.05
    clock.t += 0.01                                             # 0.31 s old
    assert [adapter.tick() for _ in range(5)] == [(1003, ""), (1003, ""), (1003, ""), None, None]
    assert robot.ids == [1008] * 6 + [1003] * 3 and robot.requests[-1].parameter == ""
    adapter.on_twist(0.1, 0.0, 0.0)                             # a new command: moves again
    assert adapter.tick()[0] == API_MOVE


def test_a_zero_command_is_a_stopmove_not_a_move_of_zero():
    adapter, robot, clock = bridge()
    adapter.on_twist(0.2, 0.0, 0.0)
    adapter.tick()
    adapter.on_twist(0.0, 0.0, 0.0)
    assert [adapter.tick() for _ in range(4)] == [(1003, "")] * 3 + [None]
    assert all(json.loads(m.parameter) != {"x": 0.0, "y": 0.0, "z": 0.0} for m in robot.requests if m.parameter)


def test_shutdown_sends_stopmove_whatever_the_state():
    adapter, robot, _ = bridge()
    adapter.on_twist(0.2, 0.0, 0.0)
    adapter.tick()
    pauses = []
    assert adapter.stop(pause=lambda: pauses.append(1)) == 3 and robot.ids == [1008, 1003, 1003, 1003] and len(pauses) == 3
    assert adapter.tick() is None                               # and the old command is gone
    idle, robot2, _ = bridge()
    idle.stop()
    assert robot2.ids == [1003] * 3                             # also if it never moved


def test_without_enable_nothing_is_published_but_the_same_is_decided():
    adapter, robot, clock = bridge(enabled=False)
    adapter.on_twist(0.2, 0.0, 0.3)
    assert adapter.tick() == (1008, '{"x": 0.2, "y": 0.0, "z": 0.3}')
    adapter.stop()
    assert robot.requests == [] and [(i, p) for _, i, p, _ in adapter.log] == [(1008, '{"x": 0.2, "y": 0.0, "z": 0.3}')] + [(1003, "")] * 3
    assert not any(published for *_, published in adapter.log)


def test_only_the_two_api_ids_can_be_sent_and_lowcmd_appears_nowhere():
    adapter, robot, _ = bridge()
    with pytest.raises(ValueError):
        adapter._send(1001)                                     # e.g. Damp: not ours to send
    with pytest.raises(ValueError):
        fill_request(SimpleNamespace(header=SimpleNamespace(identity=SimpleNamespace(api_id=0)), parameter=""), 1002)
    assert robot.requests == []
    for name in ("unitree_bridge.py", "nudge.py", "preflight.py"):
        text = (ROOT / "ros" / name).read_text(encoding="utf-8")
        code = "\n".join(line for line in text.split('"""', 2)[2].splitlines() if not line.strip().startswith("#"))
        assert "lowcmd" not in code.lower() and "create_publisher(Request" not in code.replace("create_publisher(Request, cfg.request_topic, 10) if a.enable", "")
    assert "create_publisher" not in (ROOT / "ros" / "preflight.py").read_text(encoding="utf-8")       # preflight cannot send anything
    assert move_parameter(0.123456, 0, 0) == '{"x": 0.1235, "y": 0.0, "z": 0.0}'


def test_preflight_says_what_is_missing():
    cfg = BridgeConfig()
    good = {"/api/sport/request": ["unitree_api/msg/Request"], "/sportmodestate": ["unitree_go/msg/SportModeState"]}
    stamps = [k / 500.0 for k in range(1501)]
    ok, lines = preflight_report(good, cfg, 1, stamps, 1, 0, 3.0)
    assert ok and "500 Hz" in lines[1] and "mode 1, error_code 0" in lines[2]
    assert not preflight_report({}, cfg, 0, [], None, None, 3.0)[0]
    ok, lines = preflight_report(good, cfg, 0, stamps, 1, 0, 3.0)
    assert not ok and "nobody subscribes" in lines[0]
    ok, lines = preflight_report(good, cfg, 1, [], None, None, 3.0)
    assert not ok and "0 message(s) arrived" in lines[1]
    ok, lines = preflight_report({**good, "/api/sport/request": ["std_msgs/msg/String"]}, cfg, 1, stamps, 1, 0, 3.0)
    assert not ok and lines[0].startswith("WRONG")
    assert not preflight_report(good, cfg, 1, stamps, 1, 1001, 3.0)[0]            # an error code is not ok


def test_a_nudge_gives_delay_speed_ratio_and_the_distance_after_the_stop():
    rows, x = [], 0.0
    for k in range(250):                                        # 50 Hz, 5 s: command 0.2 m/s from 0.5 s to 1.5 s
        t = k / 50.0
        cmd = 0.2 if 0.5 <= t < 1.5 else 0.0
        speed = 0.16 if 0.7 <= t < 1.8 else 0.0                 # starts 0.2 s late, walks at 80 %, stops 0.3 s late
        x += speed / 50.0
        rows.append({"t": t, "cmd": cmd, "speed": speed, "x": x, "y": 0.0})
    res = analyse_nudge(rows)
    assert abs(res["delay_s"] - 0.2) < 0.03 and abs(res["speed_ratio"] - 0.8) < 0.01
    assert abs(res["stop_time_s"] - 0.3) < 0.05 and abs(res["after_stop_m"] - 0.16 * 0.3) < 0.01
    never = analyse_nudge([{**r, "speed": 0.0, "x": 0.0} for r in rows])
    assert never["delay_s"] is None and never["speed_ratio"] == 0.0 and never["after_stop_m"] == 0.0
    assert analyse_nudge([])["samples"] == 0


def test_the_follower_may_not_be_faster_than_the_bridge():
    from ros import core
    from ssp import navconfig
    settings = navconfig.load(ROOT / "config" / "nav.b2.yaml")
    ros_cfg, caps = navconfig.section(settings, "ros", core.RosConfig), navconfig.section(settings, "unitree", BridgeConfig)
    assert core.check_follower_within_bridge(ros_cfg, caps) is None and ros_cfg.command_topic == caps.cmd_topic == "/cmd_vel"
    ros_cfg.max_vx = 1.2                                        # above the bridge's cap of 1.0 (0.2 until 29 Nov)
    assert "1.20" in core.check_follower_within_bridge(ros_cfg, caps)


# ------------------------------------------------------------------ the real nodes, if ROS is here
def _ros():
    try:
        import geometry_msgs.msg  # noqa: F401
        import rclpy  # noqa: F401
        return True
    except ImportError:
        return False


needs_ros = pytest.mark.skipif(not _ros(), reason="no ROS 2 (rclpy, geometry_msgs) in this environment")
ENV = {**os.environ, "ROS_DOMAIN_ID": os.environ.get("SSP_TEST_DOMAIN_ID", "87"), "ROS_LOCALHOST_ONLY": "1"}   # not the robot's network


@needs_ros
def test_the_bridge_in_shadow_mode_ends_cleanly_on_sigint_and_on_sigterm_twice(tmp_path):
    for signals in ([signal.SIGINT], [signal.SIGINT, signal.SIGTERM, signal.SIGINT]):
        p = subprocess.Popen([sys.executable, str(ROOT / "ros" / "unitree_bridge.py"), "--log", str(tmp_path / "bridge.jsonl")],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV, cwd=tmp_path)
        time.sleep(3.0)
        for s in signals:
            p.send_signal(s)
            time.sleep(0.12)                 # the next one lands inside the shutdown: that used to end in a traceback
        out, err = p.communicate(timeout=20)
        assert p.returncode == 0, err[-800:]
        assert "Traceback" not in out + err, err[-800:]
        assert "SHADOW MODE" in err and "SHADOW: StopMove would have been sent 3 times" in out


@needs_ros
def test_the_bridge_refuses_enable_without_the_unitree_messages_and_preflight_fails_without_a_robot(tmp_path):
    try:
        import unitree_api  # noqa: F401
        pytest.skip("unitree_api is installed here: this could be a robot's computer")
    except ImportError:
        pass
    p = subprocess.run([sys.executable, str(ROOT / "ros" / "unitree_bridge.py"), "--enable"], capture_output=True, text=True, env=ENV, cwd=tmp_path, timeout=30)
    assert p.returncode == 2 and "REFUSED" in p.stderr and "Traceback" not in p.stderr
    p = subprocess.run([sys.executable, str(ROOT / "ros" / "preflight.py"), "--listen", "1"], capture_output=True, text=True, env=ENV, cwd=tmp_path, timeout=30)
    assert p.returncode == 1 and "PREFLIGHT FAILED: nothing was sent" in p.stdout and "MISSING" in p.stdout and "Traceback" not in p.stdout + p.stderr
