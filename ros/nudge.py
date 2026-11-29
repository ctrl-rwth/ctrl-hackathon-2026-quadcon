#!/usr/bin/env python3
"""One short command to the B2 through the bridge, and what the robot did with it.

    python3 ros/nudge.py --vx 0.2 --duration 1.0        # forward
    python3 ros/nudge.py --wz 0.3 --duration 1.0        # turn left

Publishes the command on /cmd_vel for --duration seconds, then a zero command (the bridge
answers with StopMove), then listens for --settle seconds. ros/unitree_bridge.py must run;
whether the robot moves is the bridge's decision (--enable or shadow).

Before anything is published it waits for /sportmodestate and for a subscriber on /cmd_vel;
without either it sends nothing and exits with 1. Ctrl-C at any time: zero commands, then out.

Writes one CSV row per state message (time, phase, the command, measured velocity, yaw speed,
position, mode, error_code) and prints: the delay from the first command to the robot moving,
measured speed / commanded speed, and how far it travelled after the last command.
The measured speed is the length of SportModeState.velocity (x, y): its frame (body or world)
is not confirmed, the length is the same in both. CONFIRM the units (m/s, rad/s).
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ros import core  # noqa: E402
from ros.unitree_adapter import BridgeConfig, analyse_nudge  # noqa: E402
from ssp import navconfig  # noqa: E402

MAX_DURATION_S = 3.0        # a nudge is short. CONFIRM
BEFORE_S = 0.5              # the state is logged this long before the command


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vx", type=float, default=0.0, help="m/s forward")
    ap.add_argument("--vy", type=float, default=0.0, help="m/s to the left")
    ap.add_argument("--wz", type=float, default=0.0, help="rad/s, counter-clockwise")
    ap.add_argument("--duration", type=float, default=1.0, help=f"seconds, at most {MAX_DURATION_S}")
    ap.add_argument("--settle", type=float, default=3.0, help="seconds to listen after the stop")
    ap.add_argument("--config", default=str(ROOT / "config" / "nav.b2.yaml"))
    ap.add_argument("--csv", help="default: ssp_nudge_<time>.csv")
    a, ros_args = ap.parse_known_args()
    cfg = navconfig.section(navconfig.load(a.config), "unitree", BridgeConfig)
    vx, vy, wz = cfg.limits.clip(a.vx, a.vy, a.wz)
    if (vx, vy, wz) != (a.vx, a.vy, a.wz):
        print(f"clipped to the caps: vx {vx}, vy {vy} m/s, wz {wz} rad/s")
    if not any(abs(v) > 1e-6 for v in (vx, vy, wz)) or not 0.1 <= a.duration <= MAX_DURATION_S:
        print(f"REFUSED: give a speed that is not zero and a duration of 0.1 to {MAX_DURATION_S} s. Nothing was sent.", file=sys.stderr)
        return 2
    turn = abs(wz) > 1e-6 and abs(vx) < 1e-6 and abs(vy) < 1e-6

    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    try:
        from unitree_go.msg import SportModeState
    except ImportError as e:
        print(f"REFUSED: the message package unitree_go is not sourced ({e}): the nudge could not be measured. Nothing was sent.", file=sys.stderr)
        return 2

    core.init_ros(rclpy, ros_args)
    node = Node("ssp_nudge")
    pub = node.create_publisher(Twist, cfg.cmd_topic, 10)
    rows: list[dict] = []
    now = {"phase": "wait", "cmd": (0.0, 0.0, 0.0)}

    def on_state(msg) -> None:
        c = now["cmd"]
        rows.append({"t": time.monotonic(), "phase": now["phase"], "cmd_vx": c[0], "cmd_vy": c[1], "cmd_wz": c[2],
                     "vx": float(msg.velocity[0]), "vy": float(msg.velocity[1]), "vz": float(msg.velocity[2]), "yaw_speed": float(msg.yaw_speed),
                     "x": float(msg.position[0]), "y": float(msg.position[1]), "z": float(msg.position[2]),
                     "mode": int(msg.mode), "error_code": int(msg.error_code)})

    def send(x: float, y: float, z: float) -> None:
        t = Twist()
        t.linear.x, t.linear.y, t.angular.z = float(x), float(y), float(z)
        pub.publish(t)

    def phase(name: str, seconds: float, cmd=None) -> bool:
        """Runs one phase; publishes `cmd` at the bridge's rate if given. False if stopped."""
        now["phase"], now["cmd"] = name, cmd or (0.0, 0.0, 0.0)
        end, next_send = time.monotonic() + seconds, 0.0
        while time.monotonic() < end and rclpy.ok() and not core.STOP.is_set():
            if cmd is not None and time.monotonic() >= next_send:
                send(*cmd)
                next_send = time.monotonic() + 1.0 / cfg.rate_hz
            rclpy.spin_once(node, timeout_sec=0.01)
        return not core.STOP.is_set()

    node.create_subscription(SportModeState, cfg.state_topic, on_state, qos_profile_sensor_data)
    code = 0
    try:
        deadline = time.monotonic() + 3.0
        core.spin(rclpy, node, until=lambda: (rows and node.count_subscribers(cfg.cmd_topic) >= 1) or time.monotonic() > deadline)
        if not rows or node.count_subscribers(cfg.cmd_topic) < 1:
            missing = ([] if rows else [f"no message on {cfg.state_topic}"]) + ([] if node.count_subscribers(cfg.cmd_topic) >= 1 else
                                                                               [f"nobody listens on {cfg.cmd_topic}: start ros/unitree_bridge.py"])
            print("REFUSED: " + "; ".join(missing) + ". Nothing was sent.", file=sys.stderr)
            return 1
        del rows[:]
        ok = phase("before", BEFORE_S) and phase("command", a.duration, (vx, vy, wz))
        phase("zero", 0.5, (0.0, 0.0, 0.0))                      # the bridge answers a zero command with StopMove
        if ok:
            phase("after", a.settle)
        else:
            code = 130
    finally:
        try:
            for _ in range(3):
                send(0.0, 0.0, 0.0)
                time.sleep(0.05)
        except Exception as e:
            print(f"could not publish a last zero command ({type(e).__name__}: {e}); the bridge stops by its timeout", flush=True)
        path = Path(a.csv or f"ssp_nudge_{time.strftime('%Y%m%d_%H%M%S')}.csv")
        if rows:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            cmd = wz if turn else math.hypot(vx, vy)
            samples = [{"t": r["t"], "cmd": cmd if r["phase"] == "command" else 0.0,
                        "speed": r["yaw_speed"] if turn else math.hypot(r["vx"], r["vy"]), "x": r["x"], "y": r["y"]} for r in rows]
            res = analyse_nudge(samples, turn)
            unit = "rad/s" if turn else "m/s"
            say = lambda v, u: "not seen in the data" if v is None else f"{v} {u}"
            print(f"nudge: commanded {cmd:.2f} {unit} for {a.duration:.1f} s; {len(rows)} state samples -> {path}")
            print(f"  delay until the robot moved:        {say(res['delay_s'], 's')}")
            print(f"  measured speed / commanded speed:   {say(res['speed_ratio'], '')}  (peak measured {say(res['peak_speed'], unit)})")
            print(f"  time to stand after the last command: {say(res['stop_time_s'], 's')}")
            if not turn:
                print(f"  distance travelled after the last command: {say(res['after_stop_m'], 'm')}")
            print(f"  mode {rows[-1]['mode']}, error_code {rows[-1]['error_code']} at the end", flush=True)
        core.shutdown(rclpy, node)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
