"""The pipeline's two seams: sensor source and robot base, the watchdog, the robot config."""
import math

import numpy as np
import pytest

from ssp import interfaces as I


def test_watchdog_stops_after_half_a_second_and_clips_speed():
    now = [0.0]
    w = I.Watchdog(I.SpeedLimits(vx=0.6, vy=0.3, wz=1.0), timeout_s=0.5, clock=lambda: now[0])
    assert w.command() == (0.0, 0.0, 0.0)                    # nothing commanded yet
    assert w.set(2.0, -1.0, 5.0) == (0.6, -0.3, 1.0)         # hard limits
    now[0] = 0.4
    assert w.command() == (0.6, -0.3, 1.0)
    now[0] = 0.51
    assert w.command() == (0.0, 0.0, 0.0)                    # no new command for 0.5 s: stop
    w.set(0.1, 0.0, 0.0)
    w.stop()
    assert w.command() == (0.0, 0.0, 0.0)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
def test_watchdog_treats_nonsense_as_stop(bad):
    w = I.Watchdog(clock=lambda: 0.0)
    assert w.set(bad, 0.0, 0.0) == (0.0, 0.0, 0.0)
    assert w.set(0.1, 0.0, bad) == (0.0, 0.0, 0.0)


def test_observation_maps_a_point_through_the_mount_and_the_pose():
    obs = I.Observation("f", 0.0, np.zeros((2, 2, 3), np.uint8), None, (1, 1, 0, 0),
                        pose=(10.0, 5.0, math.pi / 2), mount=I.CameraMount(forward_m=0.4, left_m=0.0))
    x, y = obs.to_map(1.6, 0.5)                              # 2 m ahead of the body, 0.5 m to its left
    assert (x, y) == pytest.approx((9.5, 7.0))
    assert I.Observation("f", 0.0, obs.colour, None, (1, 1, 0, 0)).to_map(1.0, 0.0) is None


def test_live_adapters_say_what_is_missing(tmp_path):
    with pytest.raises(I.NotConfigured, match="does not exist"):
        I.load_robot_config(tmp_path / "robot.yaml")
    example = (tmp_path / "robot.yaml")
    example.write_text(open("config/robot.example.yaml", encoding="utf-8").read(), encoding="utf-8")
    with pytest.raises(I.NotConfigured) as e:
        I.load_robot_config(example)
    for key in ("network.robot_ip", "topics.colour", "topics.command", "extrinsics.camera_in_lidar_xyz_m", "ros.distro"):
        assert key in str(e.value)
    with pytest.raises(I.NotConfigured):
        I.LiveSource(example)
    with pytest.raises(I.NotConfigured):
        I.UnitreeB2(example)


def test_no_ip_address_or_topic_name_outside_the_config_folder():
    """Connection details belong in config/ only."""
    import re
    from pathlib import Path
    ip = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
    topic = re.compile(r"[\"'](/(?:camera|scan|imu|tf|cmd_vel|rslidar|filter|b2|api)[\w/]*)[\"']")
    offenders = []
    for folder in ("ssp", "sim", "tools"):
        for path in Path(folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            offenders += [f"{path}: {m}" for m in ip.findall(text)] + [f"{path}: {m}" for m in topic.findall(text)]
    assert not offenders, offenders


def test_core_modules_do_not_import_ros():
    from pathlib import Path
    for path in list(Path("ssp").glob("*.py")) + list(Path("sim").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "import rclpy" not in text and "from rclpy" not in text and "import rospy" not in text, path


