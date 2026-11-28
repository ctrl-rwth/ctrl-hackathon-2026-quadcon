"""Disturbances of the simulated base, for robustness tests of the navigation.

The kinematic base in `sim/robot.py` does exactly what it is told. A real B2 does not: its
commands arrive late, its speed is not the commanded one, it ignores very small commands and it
slips sideways. Each of these can be switched on in `SimBase` (sim/adapters.py), alone or all
together; `people` switches on two people walking through the site (sim/people.py).

    command delay   the command that acts at time t is the one the stack gave at t - 0.2 s
                    (simulator time); zero before the first one is that old. With a step that
                    does not divide the delay, the newest command at least `command_delay_s` old
                    acts (zero-order hold), so the delay is between 0.2 s and 0.2 s + one step.
    speed scale     the base moves 0.8 or 1.2 times as fast as commanded, on all three axes
                    (vx, vy and the yaw rate): an odometry scale error of the walking controller.
    dead band       a commanded translation whose speed hypot(vx, vy) is below 0.05 m/s gives no
                    translation at all; above it the command is passed unchanged (a hard dead
                    band, not a shifted one). The yaw rate has its own dead band: a commanded
                    |wz| below 0.13 rad/s gives no turn. Both act on the command, before the
                    speed scale: the controller ignores the small command, then walks too fast
                    or too slow.
    lateral slip    while the base translates it drifts perpendicular to its direction of travel
                    with a velocity s(t) * speed, where s(t) is a random process with standard
                    deviation `slip_sigma` and correlation time `slip_tau_s` (Ornstein-Uhlenbeck,
                    sampled exactly at every step). No translation, no slip.

Order inside one step: watchdog and speed limits (unchanged, in SimBase) -> delay -> dead band ->
speed scale -> slip. The disturbances are the robot's reaction to a command the watchdog has
accepted; they can push the actual speed above the speed limits (scale 1.2), as a real
controller's scale error would.

What this does not model: delay jitter or dropped commands; acceleration limits (a step change of
the command is a step change of the speed); slip in yaw; slip that depends on the floor; a speed
error that differs between axes. The base still sets its pose kinematically.

Everything here is plain Python and numpy, so it is tested without MuJoCo.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, fields, replace

import numpy as np

COMMAND_DELAY_S = 0.2        # owner's specification
SLOW, FAST = 0.8, 1.2        # owner's specification
DEAD_BAND_MPS = 0.05         # owner's specification
# Small yaw rates: the same 0.05 m/s applied to the feet. The B2's feet stand about 0.38 m from
# the body centre (hips at +-0.33 m, +-0.19 m in the stand pose), so a turn whose feet move
# slower than 0.05 m/s is 0.05 / 0.38 = 0.13 rad/s. CONFIRM on the robot: command 0.1 rad/s and watch.
DEAD_BAND_RADPS = 0.13
# Slip magnitude: 5 % of the speed (rms), i.e. about 2.5 cm/s sideways at 0.5 m/s. A walking
# robot that holds its heading by IMU drifts a few centimetres per metre on a flat floor. CONFIRM
SLIP_SIGMA = 0.05
# Slip correlation time: 1 s, about two trot cycles of the B2 (about 2 Hz): a foot-placement bias
# lasts a few steps, so the drift adds up over half a metre instead of averaging out in one control
# tick. CONFIRM
SLIP_TAU_S = 1.0
PEOPLE = 2                   # owner's specification


@dataclass(frozen=True)
class Disturbances:
    """One robustness case. The defaults disturb nothing."""
    command_delay_s: float = 0.0
    speed_scale: float = 1.0
    dead_band_mps: float = 0.0       # translation speeds below this give no translation
    dead_band_radps: float = 0.0     # yaw rates below this give no turn
    slip_sigma: float = 0.0          # rms of the lateral slip velocity, per m/s of speed
    slip_tau_s: float = SLIP_TAU_S   # correlation time of the slip
    people: int = 0                  # people walking through the site (built into SimRobot)
    seed: int = 0                    # slip noise and the people's routes

    @property
    def active(self) -> bool:
        """True if anything is disturbed (the seed alone disturbs nothing)."""
        return replace(self, seed=0) != Disturbances()

    def describe(self) -> str:
        """Short text for a report, e.g. 'delay 0.2 s, speed x0.8, 2 people'."""
        parts = []
        if self.command_delay_s:
            parts.append(f"delay {self.command_delay_s:g} s")
        if self.speed_scale != 1.0:
            parts.append(f"speed x{self.speed_scale:g}")
        if self.dead_band_mps or self.dead_band_radps:
            parts.append(f"dead band {self.dead_band_mps:g} m/s, {self.dead_band_radps:g} rad/s")
        if self.slip_sigma:
            parts.append(f"slip {100 * self.slip_sigma:g} % of speed, tau {self.slip_tau_s:g} s")
        if self.people:
            parts.append(f"{self.people} {'person' if self.people == 1 else 'people'}")
        return ", ".join(parts) or "none"


_DELAY = Disturbances(command_delay_s=COMMAND_DELAY_S)
_DEAD_BAND = Disturbances(dead_band_mps=DEAD_BAND_MPS, dead_band_radps=DEAD_BAND_RADPS)
_SLIP = Disturbances(slip_sigma=SLIP_SIGMA)
_PEOPLE = Disturbances(people=PEOPLE)

PRESETS: dict[str, Disturbances] = {
    "none": Disturbances(),
    "delay": _DELAY,
    "slow": Disturbances(speed_scale=SLOW),
    "fast": Disturbances(speed_scale=FAST),
    "dead_band": _DEAD_BAND,
    "slip": _SLIP,
    "people": _PEOPLE,
}
# All together. The two speed scales exclude each other, so there are two of these; run both.
PRESETS["all"] = Disturbances(command_delay_s=COMMAND_DELAY_S, speed_scale=SLOW, dead_band_mps=DEAD_BAND_MPS,
                              dead_band_radps=DEAD_BAND_RADPS, slip_sigma=SLIP_SIGMA, people=PEOPLE)
PRESETS["all_fast"] = replace(PRESETS["all"], speed_scale=FAST)

# The owner's cases, in the order of the report.
CASES = ("none", "delay", "slow", "fast", "dead_band", "slip", "people", "all", "all_fast")


def parse(spec: str | Disturbances | None, seed: int | None = None) -> Disturbances:
    """'delay', 'delay,slip', 'all', '' or None -> one Disturbances with this seed (default 0).
    A Disturbances is passed through, with `seed` if one is given.

    A comma list takes every field that one of the named presets changes; two presets that set
    the same field to different values (for example 'slow,fast') are an error."""
    if isinstance(spec, Disturbances):
        return spec if seed is None else replace(spec, seed=seed)
    names = [n.strip().lower().replace("-", "_") for n in (spec or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in PRESETS]
    if unknown:
        raise ValueError(f"unknown disturbance {unknown}; known: {sorted(PRESETS)}")
    neutral = Disturbances()
    values: dict[str, object] = {}
    for name in names:
        for f in fields(Disturbances):
            v = getattr(PRESETS[name], f.name)
            if f.name == "seed" or v == getattr(neutral, f.name):
                continue
            if f.name in values and values[f.name] != v:
                raise ValueError(f"{spec!r}: two values for {f.name} ({values[f.name]} and {v})")
            values[f.name] = v
    return replace(neutral, seed=seed or 0, **values)


class BaseResponse:
    """What the base does with the accepted command of each step, under `Disturbances`.

    Call once per simulator step with the simulator time at the start of the step:
    `vx, vy, wz = response(t, dt, *watchdog.command())`. Keeps the command history (delay) and the
    slip state, and draws its random numbers from its own generator, seeded from
    `Disturbances.seed`, so the simulator's sensor noise is the same with and without it."""

    _EPS = 1e-9                      # simulator time is a sum of floats: 0.1 + 0.1 + 0.1 != 0.3

    def __init__(self, disturb: Disturbances):
        self.d = disturb
        self._history: deque[tuple[float, tuple[float, float, float]]] = deque()
        self._slip = 0.0
        self._rng = np.random.default_rng([disturb.seed, 2])

    def delayed(self, t: float, command: tuple[float, float, float]) -> tuple[float, float, float]:
        """The command given at t - command_delay_s (the newest one at least that old), else zero."""
        if self.d.command_delay_s <= 0:
            return command
        self._history.append((t, command))
        due = t - self.d.command_delay_s + self._EPS
        while len(self._history) > 1 and self._history[1][0] <= due:
            self._history.popleft()
        stamp, old = self._history[0]
        return old if stamp <= due else (0.0, 0.0, 0.0)

    def dead_band(self, vx: float, vy: float, wz: float) -> tuple[float, float, float]:
        if math.hypot(vx, vy) < self.d.dead_band_mps:
            vx = vy = 0.0
        if abs(wz) < self.d.dead_band_radps:
            wz = 0.0
        return vx, vy, wz

    def slip(self, dt: float, vx: float, vy: float) -> tuple[float, float]:
        """Add the drift perpendicular to the direction of travel. The slip process advances at
        every step, translating or not, so its course depends on time only."""
        if self.d.slip_sigma <= 0:
            return vx, vy
        a = math.exp(-dt / self.d.slip_tau_s)
        self._slip = a * self._slip + math.sqrt(1.0 - a * a) * self.d.slip_sigma * float(self._rng.standard_normal())
        return vx - self._slip * vy, vy + self._slip * vx       # (vx, vy) + s * (vx, vy) turned 90 deg left

    def __call__(self, t: float, dt: float, vx: float, vy: float, wz: float) -> tuple[float, float, float]:
        vx, vy, wz = self.delayed(t, (vx, vy, wz))
        vx, vy, wz = self.dead_band(vx, vy, wz)
        k = self.d.speed_scale
        vx, vy, wz = k * vx, k * vy, k * wz
        vx, vy = self.slip(dt, vx, vy)
        return vx, vy, wz
