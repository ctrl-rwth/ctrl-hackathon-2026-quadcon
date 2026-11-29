"""Velocity commands -> the Unitree B2, through the sport request topic of unitree_ros2.

    /cmd_vel (geometry_msgs/Twist)  ->  UnitreeMoveAdapter  ->  /api/sport/request (unitree_api/msg/Request)

This file has no ROS import: it decides WHAT is sent and when, and is tested without a robot
(tests/test_unitree_bridge.py). ros/unitree_bridge.py turns it into a node; ros/preflight.py
and ros/nudge.py use the pure parts at the bottom.

Confirmed on the robot's computer and in unitreerobotics/unitree_ros2 (ros2_b2_sport_client):
    topic      /api/sport/request, unitree_api/msg/Request, queue depth 10
    Move       header.identity.api_id = 1008, parameter = the JSON string {"x": vx, "y": vy, "z": vyaw}
    StopMove   header.identity.api_id = 1003, no parameter
    state      /sportmodestate, unitree_go/msg/SportModeState
Not confirmed (CONFIRM, each marked where it is used):
    the units of vx, vy, vyaw (taken as m/s and rad/s, body frame, x forward, y left)
    how often the robot expects a request (20 Hz is used)
    whether the robot stops by itself when requests stop: this adapter does not rely on it,
    it sends StopMove; if the process is killed (kill -9, power, network) nothing sends it,
    and the robot's own remote control is the only stop.

Only the two API ids above are ever sent. Nothing here or in the nodes touches /lowcmd, and
nothing stands the robot up, changes its mode or its gait.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass

from ssp.interfaces import SpeedLimits

API_MOVE = 1008
API_STOP_MOVE = 1003
ALLOWED_API_IDS = (API_MOVE, API_STOP_MOVE)
# No setting may lift the caps above these: a typing mistake in the settings file must not
# become a fast robot. Raised from 0.5 m/s and 0.8 rad/s on 29 Nov 2026 on Oguz's instruction, together
# with the caps in config/nav.b2.yaml (0.2 -> 1.0 m/s, 0.3 -> 1.0 rad/s). CONFIRM with the supervisor:
# on the robot only 0.2 m/s has been commanded so far (ros/nudge.py, 28 Nov).
HARD_MAX_V = 1.0            # m/s
HARD_MAX_W = 1.0            # rad/s


@dataclass
class BridgeConfig:
    """Section `unitree:` of the settings file (config/nav.b2.yaml)."""
    request_topic: str = "/api/sport/request"
    state_topic: str = "/sportmodestate"
    cmd_topic: str = "/cmd_vel"                # geometry_msgs/Twist in
    max_vx: float = 0.2                        # caps of the bridge when the settings file names none: slow.
    max_vy: float = 0.2                        # config/nav.b2.yaml sets 1.0 m/s and 1.0 rad/s since 29 Nov
    max_wz: float = 0.3                        # rad/s
    timeout_s: float = 0.3                     # a Twist older than this is no command any more
    rate_hz: float = 20.0                      # requests per second. CONFIRM what the robot expects
    stop_repeats: int = 3                      # StopMove is sent this often in a row: one request may be lost. CONFIRM

    def __post_init__(self):
        if not (0 < self.max_vx <= HARD_MAX_V and 0 < self.max_vy <= HARD_MAX_V and 0 < self.max_wz <= HARD_MAX_W):
            raise ValueError(f"unitree caps ({self.max_vx}, {self.max_vy} m/s, {self.max_wz} rad/s) must be above 0 and at most "
                             f"{HARD_MAX_V} m/s and {HARD_MAX_W} rad/s (ros/unitree_adapter.py)")
        if not (0.05 <= self.timeout_s <= 1.0 and 5.0 <= self.rate_hz <= 100.0 and self.stop_repeats >= 1):
            raise ValueError("unitree: timeout_s must be 0.05 to 1 s, rate_hz 5 to 100, stop_repeats at least 1")

    @property
    def limits(self) -> SpeedLimits:
        return SpeedLimits(self.max_vx, self.max_vy, self.max_wz)


def move_parameter(vx: float, vy: float, wz: float) -> str:
    """The parameter of a Move request: {"x": vx, "y": vy, "z": vyaw}. Units CONFIRM (m/s, rad/s)."""
    return json.dumps({"x": round(float(vx), 4), "y": round(float(vy), 4), "z": round(float(wz), 4)})


def fill_request(msg, api_id: int, parameter: str = ""):
    """A unitree_api/msg/Request for one of the two calls. Everything else in it stays as constructed."""
    if api_id not in ALLOWED_API_IDS:
        raise ValueError(f"api_id {api_id} is not sent by this adapter: only {ALLOWED_API_IDS}")
    msg.header.identity.api_id = int(api_id)
    msg.parameter = parameter
    return msg


class UnitreeMoveAdapter:
    """Twist in, at most one request per tick out.

        on_twist(vx, vy, wz)   a velocity command arrived (clipped to the caps)
        tick()                 call at config.rate_hz: sends Move while there is a fresh command
                               that is not zero; sends StopMove stop_repeats times when the
                               command runs out (older than timeout_s) or becomes zero; then
                               sends nothing until the next command
        stop()                 StopMove now, stop_repeats times: on Ctrl-C and on any exception

    `publish(api_id, parameter)` is only ever called when `enabled`. Not enabled (shadow mode)
    everything is decided the same way and recorded in `log`, and nothing is published.

    A zero command is answered with StopMove, not Move(0, 0, 0): what the B2 does with a Move of
    zero (stand, or step on the spot) is not known. CONFIRM
    Before the first command nothing is sent at all: starting the bridge does not touch the robot."""

    def __init__(self, config: BridgeConfig, publish, enabled: bool, clock=time.monotonic):
        self.config, self.enabled, self._publish, self._clock = config, bool(enabled), publish, clock
        self._cmd = (0.0, 0.0, 0.0)
        self._at = -math.inf
        self._moving = False
        self._stops_left = 0
        self.log: list[tuple[float, int, str, bool]] = []      # (time, api_id, parameter, really published)
        self.moves = self.stops = 0

    def on_twist(self, vx: float, vy: float, wz: float) -> tuple[float, float, float]:
        if not all(math.isfinite(v) for v in (vx, vy, wz)):
            vx = vy = wz = 0.0                                 # not a number: that is a stop
        self._cmd, self._at = self.config.limits.clip(vx, vy, wz), self._clock()
        return self._cmd

    def _send(self, api_id: int, parameter: str = "") -> tuple[int, str]:
        if api_id not in ALLOWED_API_IDS:
            raise ValueError(f"api_id {api_id} is not sent by this adapter: only {ALLOWED_API_IDS}")
        self.log.append((self._clock(), api_id, parameter, self.enabled))
        del self.log[:-2000]
        if api_id == API_MOVE:
            self.moves += 1
        else:
            self.stops += 1
        if self.enabled:
            self._publish(api_id, parameter)
        return api_id, parameter

    def tick(self) -> tuple[int, str] | None:
        """What was sent this tick (or would have been, in shadow mode), None = nothing."""
        fresh = self._clock() - self._at <= self.config.timeout_s
        if fresh and any(abs(v) > 1e-6 for v in self._cmd):
            self._moving, self._stops_left = True, self.config.stop_repeats
            return self._send(API_MOVE, move_parameter(*self._cmd))
        self._moving = False
        if self._stops_left > 0:
            self._stops_left -= 1
            return self._send(API_STOP_MOVE)
        return None

    def stop(self, pause=None) -> int:
        """StopMove, stop_repeats times, whatever the state. Returns how many were sent (or would
        have been). pause(): called after each one, e.g. a short sleep so that it leaves the machine."""
        self._cmd, self._at, self._moving, self._stops_left = (0.0, 0.0, 0.0), -math.inf, False, 0
        for _ in range(self.config.stop_repeats):
            self._send(API_STOP_MOVE)
            if pause is not None:
                pause()
        return self.config.stop_repeats


# ------------------------------------------------------------------ preflight: what must be there
def preflight_report(topics: dict[str, list[str]], config: BridgeConfig, request_listeners: int, state_stamps: list[float],
                     mode, error_code, listened_s: float) -> tuple[bool, list[str]]:
    """Read-only check before anything is sent. -> (everything is there, one line per finding).

    topics             name -> message types, as the ROS graph shows them
    request_listeners  how many subscribers the request topic has (the robot's side)
    state_stamps       arrival times of the state messages heard in `listened_s` seconds
    Says what is missing; decides nothing about whether the robot's mode allows a move:
    which modes do is not known. CONFIRM"""
    ok, lines = True, []
    types = topics.get(config.request_topic)
    if types is None:
        ok = False
        lines.append(f"MISSING  {config.request_topic}: not visible. Is the robot's ROS 2 bridge running, same ROS_DOMAIN_ID, same network?")
    elif "unitree_api/msg/Request" not in types:
        ok = False
        lines.append(f"WRONG    {config.request_topic} has type {', '.join(types)}, expected unitree_api/msg/Request")
    elif request_listeners < 1:
        ok = False
        lines.append(f"MISSING  {config.request_topic} is visible but nobody subscribes to it: a request would reach nothing")
    else:
        lines.append(f"ok       {config.request_topic} (unitree_api/msg/Request), {request_listeners} subscriber(s)")
    types = topics.get(config.state_topic)
    if types is None:
        ok = False
        lines.append(f"MISSING  {config.state_topic}: not visible")
    elif len(state_stamps) < 2:
        ok = False
        lines.append(f"MISSING  {config.state_topic} is visible ({', '.join(types)}) but {len(state_stamps)} message(s) arrived in {listened_s:.0f} s")
    else:
        rate = (len(state_stamps) - 1) / max(state_stamps[-1] - state_stamps[0], 1e-9)
        lines.append(f"ok       {config.state_topic}: {rate:.0f} Hz ({len(state_stamps)} messages in {listened_s:.0f} s)")
        lines.append(f"         mode {mode}, error_code {error_code}" + ("" if not error_code else "   <- NOT ZERO: ask the supervisor what it means before moving"))
        if error_code:
            ok = False
    return ok, lines


# ------------------------------------------------------------------ nudge: what the robot did with one command
MOVING_SHARE = 0.2          # the robot "has started" when it measures this share of the commanded speed
STANDING = 0.02             # m/s or rad/s: slower than this is standing


def analyse_nudge(rows: list[dict], turn: bool = False) -> dict:
    """What a nudge shows. rows: one per sample, with t, cmd (the commanded speed on the axis
    that was nudged, 0 before and after), speed (measured on that axis), x, y (measured position).

        delay_s          from the first command to the first sample at MOVING_SHARE of it
        speed_ratio      median measured speed in the second half of the nudge / commanded
        stop_time_s      from the last command to the first sample slower than STANDING that stays so
        after_stop_m     distance between the position at the last command and the last position
                         (for a turn: nothing, None)
    None where the data does not show it (never started, never stopped, no samples)."""
    on = [r for r in rows if abs(r["cmd"]) > 1e-6]
    out = {"samples": len(rows), "commanded": None, "delay_s": None, "speed_ratio": None, "stop_time_s": None, "after_stop_m": None,
           "peak_speed": max((abs(r["speed"]) for r in rows), default=None)}
    if not on:
        return out
    cmd, t0, t1 = on[0]["cmd"], on[0]["t"], on[-1]["t"]
    out["commanded"] = cmd
    sign = 1.0 if cmd > 0 else -1.0
    started = [r["t"] for r in rows if r["t"] >= t0 and sign * r["speed"] >= MOVING_SHARE * abs(cmd)]
    if started:
        out["delay_s"] = round(started[0] - t0, 3)
    steady = sorted(sign * r["speed"] for r in on if r["t"] >= t0 + 0.5 * (t1 - t0))
    if steady:
        out["speed_ratio"] = round(steady[len(steady) // 2] / abs(cmd), 3)
    after = [r for r in rows if r["t"] > t1]
    moving = [r["t"] for r in after if abs(r["speed"]) >= STANDING]
    if after and (not moving or moving[-1] < after[-1]["t"]):
        out["stop_time_s"] = round((moving[-1] if moving else t1) - t1, 3)
    if after and not turn:
        out["after_stop_m"] = round(math.hypot(after[-1]["x"] - on[-1]["x"], after[-1]["y"] - on[-1]["y"]), 3)
    return out
