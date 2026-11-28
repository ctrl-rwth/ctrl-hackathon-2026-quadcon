"""Live view of the motion guard in the terminal: for demos, videos and debugging.

    ros2 run motion_guard guard_view

Reads /safety/status (published by guard_node) and redraws up to 10 times per second.
Works over SSH on the robot laptop too: no window, no extra library.
"""
import json
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

# ANSI terminal codes: colours and "clear the screen".
RESET, BOLD = "\033[0m", "\033[1m"
RED, YELLOW, GREEN, CYAN, GREY = "\033[31m", "\033[33m", "\033[32m", "\033[36m", "\033[90m"
LEVEL_STYLE = {"OK": "\033[42;30m", "SLOW": "\033[43;30m",
               "STOP": "\033[41;97m", "IDLE": "\033[47;30m"}
CLEAR = "\033[H\033[2J"

BAR_METERS = 2.0  # distance shown by the distance bars
BAR_CELLS = 40    # so one character = 5 cm
SPEED_CELLS = 30


def distance_bar(distance, stop, slow):
    """40 cells: red / yellow / green zones, the obstacle as a white block, nothing behind it."""
    cell_size = BAR_METERS / BAR_CELLS
    line = ""
    for i in range(BAR_CELLS):
        start = i * cell_size
        if distance is not None and distance < start:
            line += " "  # behind the obstacle: the lidar cannot see there
        elif distance is not None and distance < start + cell_size:
            line += BOLD + "█" + RESET
        else:
            colour = RED if start < stop else YELLOW if start < slow else GREEN
            line += colour + "━" + RESET
    return line


def speed_bar(value, limit, colour):
    filled = 0 if not value else round(min(abs(value) / limit, 1.0) * SPEED_CELLS)
    return colour + "█" * filled + RESET + GREY + "·" * (SPEED_CELLS - filled) + RESET


def render(status, caption=None):
    """The whole screen as one string. caption: optional text from the demo, shown on top."""
    level = status["level"]
    reasons = ", ".join(status["reasons"]) or "all clear"
    zones = status.get("zones_m", {"stop": 0.45, "slow": 1.2})
    limits = status.get("max_speed", [0.6, 0.3, 0.8])
    distances = status["distances_m"] or {}
    asked = status["cmd_in"] or [0.0, 0.0, 0.0]
    got = status["cmd_out"]

    lines = [
        f"{BOLD} MOTION GUARD{RESET} · live view{'':37}{time.strftime('%H:%M:%S')}",
        f" {CYAN}{BOLD}{caption}{RESET}" if caption else "",
        "",
        f"   {LEVEL_STYLE.get(level, '')}{BOLD}  {level:<5} {RESET}   {reasons}",
        "",
        f" {BOLD}Free distance from the body edge{RESET}   "
        f"{RED}━ stop{RESET}  {YELLOW}━ slow{RESET}  {GREEN}━ free{RESET}  {BOLD}█{RESET} obstacle",
    ]
    for side, arrow in (("front", "▶"), ("back", "◀"), ("left", "▲"), ("right", "▼")):
        d = distances.get(side)
        label = "free" if d is None or d >= BAR_METERS else f"{d:.2f} m"
        lines.append(f"   {side:<5} {arrow} {distance_bar(d, zones['stop'], zones['slow'])} {label}")

    lines += ["", f" {BOLD}Speed{RESET}   {CYAN}█ navigation asks{RESET}   "
                  f"{GREEN}█ robot receives{RESET}"]
    for i, (name, unit) in enumerate((("forward", "m/s"), ("sideways", "m/s"),
                                      ("turning", "rad/s"))):
        lines.append(f"   {name:<8} {speed_bar(asked[i], limits[i], CYAN)} {asked[i]:+.2f} {unit}")
        lines.append(f"   {'':<8} {speed_bar(got[i], limits[i], GREEN)} {got[i]:+.2f} {unit}")

    def show(value, unit=""):
        return "n/a" if value is None else f"{value}{unit}"
    person = f"{YELLOW}YES{RESET}" if status["person_detected"] else "no"
    estop = f"{RED}{BOLD}PRESSED{RESET}" if status["estop"] else "off"
    lines += ["",
              f"   tilt {show(status['tilt_deg'], '°')}   battery {show(status['battery_pct'], '%')}"
              f"   motors {show(status['max_motor_temp_c'], '°C')}   person {person}"
              f"   e-stop {estop}",
              f"{GREY}   lidar: {status['lidar']}{RESET}"]
    return "\n".join(lines)


class GuardView(Node):

    def __init__(self):
        super().__init__("guard_view")
        self.last_draw = 0.0
        self.last_msg = None
        self.caption, self.caption_time = None, 0.0
        self.create_subscription(String, "/safety/status", self.on_status, 10)
        self.create_subscription(String, "/demo/caption", self.on_caption, 10)
        self.create_timer(1.0, self.check_alive)
        print(CLEAR + "waiting for /safety/status (is guard_node running?)", flush=True)

    def on_status(self, msg: String):
        self.last_msg = time.monotonic()
        if self.last_msg - self.last_draw < 0.1:
            return  # 10 frames per second is plenty
        self.last_draw = self.last_msg
        fresh = self.last_msg - self.caption_time < 1.0
        print(CLEAR + render(json.loads(msg.data), self.caption if fresh else None), flush=True)

    def on_caption(self, msg: String):
        self.caption, self.caption_time = msg.data, time.monotonic()

    def check_alive(self):
        if self.last_msg is not None and time.monotonic() - self.last_msg > 2.0:
            print(CLEAR + f"{RED}{BOLD} no /safety/status for 2 s: guard_node stopped?{RESET}",
                  flush=True)


def main():
    rclpy.init()
    try:
        rclpy.spin(GuardView())
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
