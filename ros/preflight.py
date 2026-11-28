#!/usr/bin/env python3
"""Read-only check before the B2 is driven from this computer. Sends nothing.

    python3 ros/preflight.py [--config config/nav.b2.yaml] [--listen 3]

Checks that /api/sport/request is visible, has the type unitree_api/msg/Request and a
subscriber (the robot's side), and that /sportmodestate arrives; prints its rate, mode and
error_code. Exit code 0 only if everything is there; otherwise 1, with what is missing.

It creates one subscription and no publisher: nothing it does can reach the robot.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ros import core  # noqa: E402
from ros.unitree_adapter import BridgeConfig, preflight_report  # noqa: E402
from ssp import navconfig  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(ROOT / "config" / "nav.b2.yaml"), help="settings file with the section unitree:")
    ap.add_argument("--listen", type=float, default=3.0, help="seconds to listen to the state topic")
    a, ros_args = ap.parse_known_args()
    cfg = navconfig.section(navconfig.load(a.config), "unitree", BridgeConfig)

    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data

    core.init_ros(rclpy, ros_args)
    node = Node("ssp_preflight")
    stamps, last = [], {}
    problems = []
    try:
        try:
            from unitree_go.msg import SportModeState

            def on_state(msg):
                stamps.append(time.monotonic())
                last["mode"], last["error_code"] = msg.mode, msg.error_code
            node.create_subscription(SportModeState, cfg.state_topic, on_state, qos_profile_sensor_data)
        except ImportError as e:
            problems.append(f"MISSING  the message package unitree_go is not sourced in this shell ({e}): source the workspace that built unitree_ros2")
        try:
            import unitree_api.msg  # noqa: F401
        except ImportError as e:
            problems.append(f"MISSING  the message package unitree_api is not sourced in this shell ({e})")
        end = time.monotonic() + a.listen
        core.spin(rclpy, node, until=lambda: time.monotonic() >= end)
        topics = {name: types for name, types in node.get_topic_names_and_types()}
        ok, lines = preflight_report(topics, cfg, node.count_subscribers(cfg.request_topic), stamps,
                                     last.get("mode"), last.get("error_code"), a.listen)
        if core.STOP.is_set():
            ok = False
            lines.append("STOPPED  before the listening time was over")
        for line in problems + lines:
            print(line, flush=True)
        ok = ok and not problems
        print("PREFLIGHT OK: nothing was sent" if ok else "PREFLIGHT FAILED: nothing was sent. Do not start the bridge with --enable.", flush=True)
        return 0 if ok else 1
    finally:
        core.shutdown(rclpy, node)


if __name__ == "__main__":
    raise SystemExit(main())
