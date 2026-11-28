#!/usr/bin/env python3
"""ROS 2 node: /cmd_vel (geometry_msgs/Twist) -> Move and StopMove requests for the Unitree B2.

    python3 ros/unitree_bridge.py                 # SHADOW: decides and logs, publishes nothing
    python3 ros/unitree_bridge.py --enable        # sends to /api/sport/request

Without --enable no publisher on the request topic exists: the node cannot move the robot,
whatever arrives on /cmd_vel. It prints and logs what it would have sent.

What is sent, and when: ros/unitree_adapter.py (UnitreeMoveAdapter). In short: Move (api_id
1008) at unitree.rate_hz while a /cmd_vel that is not zero is at most unitree.timeout_s old,
clipped to unitree.max_vx, max_vy, max_wz; StopMove (api_id 1003) three times when the command
runs out or becomes zero, on Ctrl-C, on SIGTERM and on any exception in this node. Nothing
else is ever sent, and never to /lowcmd.

This node is not a safety system. If it is killed hard (kill -9, power, network), no StopMove
is sent; whether the robot then stops by itself is NOT confirmed. The robot's own remote
control must be in the supervisor's hand.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ros import core  # noqa: E402
from ros.unitree_adapter import API_MOVE, BridgeConfig, UnitreeMoveAdapter, fill_request  # noqa: E402
from ssp import navconfig  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(ROOT / "config" / "nav.b2.yaml"), help="settings file with the section unitree:")
    ap.add_argument("--enable", action="store_true", help="really publish requests to the robot")
    ap.add_argument("--log", help="one JSON line per request (default: ssp_bridge_<time>.jsonl)")
    a, ros_args = ap.parse_known_args()
    cfg = navconfig.section(navconfig.load(a.config), "unitree", BridgeConfig)      # caps above the hard maximum: an error here

    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.node import Node

    Request = None
    if a.enable:
        try:
            from unitree_api.msg import Request
        except ImportError as e:
            print(f"REFUSED: --enable needs the message package unitree_api ({e}). Source the workspace that built unitree_ros2. "
                  "Nothing was started.", file=sys.stderr)
            return 2

    core.init_ros(rclpy, ros_args)
    node = Node("ssp_unitree_bridge")
    log_file = open(a.log or f"ssp_bridge_{time.strftime('%Y%m%d_%H%M%S')}.jsonl", "a", encoding="utf-8")
    publisher = node.create_publisher(Request, cfg.request_topic, 10) if a.enable else None

    def publish(api_id: int, parameter: str) -> None:
        publisher.publish(fill_request(Request(), api_id, parameter))

    adapter = UnitreeMoveAdapter(cfg, publish, a.enable)
    state = {"ticks": 0, "last": None, "twists": 0}

    def on_twist(msg) -> None:
        state["twists"] += 1
        adapter.on_twist(msg.linear.x, msg.linear.y, msg.angular.z)

    def on_timer() -> None:
        sent = adapter.tick()
        state["ticks"] += 1
        if sent is not None:
            log_file.write(json.dumps({"t": round(time.time(), 3), "api_id": sent[0], "parameter": sent[1], "published": a.enable}) + "\n")
        kind = None if sent is None else ("Move" if sent[0] == API_MOVE else "StopMove")
        if kind != state["last"] or (sent is not None and state["ticks"] % int(cfg.rate_hz) == 0):
            if sent is not None:
                node.get_logger().info(f"{'sent' if a.enable else 'SHADOW, would send'}: {kind} {sent[1]}")
            elif state["last"] is not None:
                node.get_logger().info("nothing to send: no command")
            state["last"] = kind
            log_file.flush()

    node.create_subscription(Twist, cfg.cmd_topic, on_twist, 10)
    node.create_timer(1.0 / cfg.rate_hz, on_timer)
    mode = (f"ENABLED: requests go to {cfg.request_topic}" if a.enable
            else f"SHADOW MODE: nothing is published, {cfg.request_topic} has no publisher from this node")
    node.get_logger().warning(f"{mode}. Listening on {cfg.cmd_topic}. Caps {cfg.max_vx:.2f}, {cfg.max_vy:.2f} m/s, {cfg.max_wz:.2f} rad/s; "
                              f"a command older than {cfg.timeout_s:.1f} s is answered with StopMove.")
    failed = None
    try:
        core.spin(rclpy, node)
    except Exception as e:                                 # whatever it is: the robot is told to stop, then the node ends
        failed = e
    finally:
        try:
            n = adapter.stop(pause=lambda: time.sleep(0.05))
            last = f"StopMove sent {n} times" if a.enable else f"SHADOW: StopMove would have been sent {n} times"
        except Exception as e:
            last = f"COULD NOT send StopMove ({type(e).__name__}: {e}): use the robot's remote control"
        print(f"ssp_unitree_bridge: {last}; {adapter.moves} Move and {adapter.stops} StopMove requests "
              f"{'sent' if a.enable else 'decided, none sent'}, {state['twists']} commands received"
              + (f"; ENDED BY AN ERROR: {type(failed).__name__}: {failed}" if failed is not None else ""), flush=True)
        log_file.close()
        core.shutdown(rclpy, node)
    return 1 if failed is not None else 0


if __name__ == "__main__":
    raise SystemExit(main())
