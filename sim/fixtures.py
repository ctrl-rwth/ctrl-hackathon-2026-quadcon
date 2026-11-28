"""Things on the simulated site that the fire-safety checklist is about: extinguishers, exit
signs, a first-aid kit and notice, a waste pile, a gas bottle, a blocked emergency exit.

Each fixture is a few coloured boxes and cylinders. The ground truth says what a person walking
the site would write for each camera-observable item of ssp/observations.py.

`MockSiteObserver` stands in for the vision-language model: it knows which fixtures are in a
batch of frames (from the simulator's segmentation image) and writes the answer a model would
give, as JSON text, with misses and errors at fixed rates. That text goes through the real
parser and the real summary rules, so those are what a simulated patrol tests.
"""
from __future__ import annotations

import json
import math
import zlib
from dataclasses import dataclass

import numpy as np

from ssp import observations as O

SEEN_PIXELS = 250            # fixture pixels in a frame for it to count as "in view"
SEEN_RANGE_M = 6.0
P_NOTICE = 0.9               # a fixture in view is recognised with this probability
P_FALSE_PROBLEM = 0.003      # per item and batch: a problem reported that is not there
P_FALSE_URGENT = 0.01        # per batch: an urgent observation that is not there (with random confidence)


@dataclass(frozen=True)
class Fixture:
    name: str
    kind: str                       # extinguisher | exit_sign | first_aid | waste_pile | gas_bottle | exit_door
    xy: tuple[float, float]         # on the floor plan; wall fixtures: the point on the wall face
    yaw_deg: float = 0.0            # direction it faces (wall fixtures: away from the wall)
    blocked: bool = False           # something stands right in front of it
    overdue: bool = False           # extinguisher: inspection sticker expired


def _f(v) -> str:
    return " ".join(f"{x:.4g}" for x in v)


def fixture_xml(f: Fixture) -> str:
    """MJCF of one fixture. Geoms are named '<fixture name>/<part>' so that the segmentation
    image tells which fixture a pixel belongs to."""
    a = math.radians(f.yaw_deg)
    dx, dy = math.cos(a), math.sin(a)
    rows = [f'<body name="{f.name}" pos="{_f((f.xy[0], f.xy[1], 0))}" euler="0 0 {f.yaw_deg:.4g}">']
    g = lambda part, kind, size, pos, rgba, extra="": rows.append(
        f'<geom name="{f.name}/{part}" type="{kind}" size="{_f(size)}" pos="{_f(pos)}" rgba="{rgba}" {extra}/>')
    flat = 'contype="0" conaffinity="0"'
    if f.kind == "extinguisher":
        g("bracket", "box", (0.02, 0.09, 0.12), (0.02, 0, 0.95), "0.2 0.2 0.2 1", flat)
        g("body", "cylinder", (0.07, 0.24), (0.10, 0, 0.92), "0.82 0.08 0.06 1")
        g("valve", "cylinder", (0.025, 0.05), (0.10, 0, 1.21), "0.1 0.1 0.1 1", flat)
        g("label", "box", (0.002, 0.045, 0.07), (0.171, 0, 0.95), "0.95 0.95 0.9 1", flat)
        g("sign", "box", (0.004, 0.10, 0.10), (0.004, 0, 1.55), "0.85 0.1 0.08 1", flat)
        if f.blocked:
            g("blocker", "box", (0.4, 0.45, 0.5), (0.65, 0, 0.5), "0.92 0.93 0.91 1")
    elif f.kind == "exit_sign":
        g("sign", "box", (0.006, 0.22, 0.11), (0.006, 0, 2.05), "0.05 0.6 0.25 1", flat)
        g("arrow", "box", (0.007, 0.08, 0.03), (0.007, 0.05, 2.05), "0.97 0.97 0.97 1", flat)
    elif f.kind == "exit_door":
        g("door", "box", (0.01, 0.5, 1.0), (0.01, 0, 1.0), "0.35 0.45 0.4 1", flat)
        g("sign", "box", (0.012, 0.22, 0.11), (0.012, 0, 2.15), "0.05 0.6 0.25 1", flat)
        if f.blocked:
            g("blocker", "box", (0.4, 0.6, 0.29), (0.6, 0, 0.29), "0.80 0.66 0.45 1")
    elif f.kind == "first_aid":
        g("kit", "box", (0.06, 0.16, 0.12), (0.06, 0, 1.25), "0.05 0.55 0.25 1")
        g("cross_v", "box", (0.062, 0.02, 0.07), (0.062, 0, 1.25), "0.97 0.97 0.97 1", flat)
        g("cross_h", "box", (0.062, 0.07, 0.02), (0.062, 0, 1.25), "0.97 0.97 0.97 1", flat)
        g("notice", "box", (0.004, 0.15, 0.21), (0.004, 0.45, 1.35), "0.96 0.96 0.92 1", flat)
        g("notice_head", "box", (0.005, 0.15, 0.03), (0.005, 0.45, 1.52), "0.05 0.55 0.25 1", flat)
    elif f.kind == "waste_pile":
        # Not hash(f.name): Python salts the hash of a string anew in every process, and the pile
        # was a different one in the mapping drive and in the patrol, and in every repeat of a run.
        rng = np.random.default_rng(zlib.crc32(f.name.encode()))
        for k in range(9):
            s = rng.uniform(0.08, 0.28, 3)
            p = (rng.uniform(-0.45, 0.45), rng.uniform(-0.45, 0.45), s[2] + (0.0 if k < 6 else 0.25))
            c = rng.uniform(0.25, 0.6)
            g(f"junk{k}", "box", s, p, f"{c:.2f} {c * 0.8:.2f} {c * 0.55:.2f} 1", f'euler="0 0 {rng.uniform(0, 90):.0f}"')
    elif f.kind == "gas_bottle":
        g("body", "cylinder", (0.115, 0.45), (0, 0, 0.45), "0.55 0.58 0.6 1")
        g("shoulder", "cylinder", (0.08, 0.06), (0, 0, 0.96), "0.75 0.2 0.15 1")
        g("valve", "cylinder", (0.03, 0.04), (0, 0, 1.06), "0.75 0.65 0.2 1", flat)
    else:
        raise ValueError(f"unknown fixture kind {f.kind!r}")
    rows.append("</body>")
    return "\n".join(rows)


def footprint(f: Fixture) -> tuple[tuple[float, float], tuple[float, float], float] | None:
    """Floor rectangle the robot must keep out of, or None for things that hang on the wall."""
    a = math.radians(f.yaw_deg)
    dx, dy = math.cos(a), math.sin(a)
    if f.kind == "waste_pile":
        return f.xy, (1.2, 1.2), f.yaw_deg
    if f.kind == "gas_bottle":
        return f.xy, (0.3, 0.3), 0.0
    if f.blocked:                                        # the thing standing in front of it
        return (f.xy[0] + 0.62 * dx, f.xy[1] + 0.62 * dy), (0.85, 1.2 if f.kind == "exit_door" else 0.9), f.yaw_deg
    if f.kind == "extinguisher":
        return (f.xy[0] + 0.1 * dx, f.xy[1] + 0.1 * dy), (0.2, 0.2), f.yaw_deg
    return None


def truth(fixtures: tuple[Fixture, ...]) -> dict[str, str]:
    """What is true on the site for each camera-observable item: 'fine', 'problem', or 'absent'
    (nothing there to see; the right report is then "please check", since a robot cannot prove
    that something does not exist)."""
    kinds = lambda k: [f for f in fixtures if f.kind == k]
    ext, exits = kinds("extinguisher"), kinds("exit_sign") + kinds("exit_door")
    t = {
        "EXTINGUISHER_PRESENT": "fine" if ext else "absent",
        "EXTINGUISHER_INSPECTION": "absent" if not ext else ("problem" if any(f.overdue for f in ext) else "fine"),
        "EXTINGUISHER_ACCESS": "absent" if not ext else ("problem" if any(f.blocked for f in ext) else "fine"),
        "ESCAPE_ROUTES_MARKED": "fine" if exits else "absent",
        "ESCAPE_ROUTES_FREE": "absent" if not exits else ("problem" if any(f.blocked for f in kinds("exit_door")) else "fine"),
        "FIRST_AID_KIT": "fine" if kinds("first_aid") else "absent",
        "FIRST_AID_NOTICE": "fine" if kinds("first_aid") else "absent",
        "NO_WASTE_ACCUMULATION": "problem" if kinds("waste_pile") else "fine",
        "GAS_BOTTLES": "problem" if kinds("gas_bottle") else "fine",
        "FIRE_DOORS": "absent",
    }
    assert set(t) == set(O.ITEM_BY_ID)
    return t


class MockSiteObserver:
    """Writes the model's JSON answer for a batch of simulated frames from ground truth."""

    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed + 2000)
        self.calls = 0

    def _in_view(self, observations) -> dict[str, tuple[int, int]]:
        """fixture name -> (index of the frame that shows it best, pixels), for fixtures in view."""
        best: dict[str, tuple[int, int]] = {}
        for k, obs in enumerate(observations):
            t = obs.truth
            model, seg = t["model"], t["segmentation"]
            ids, counts = np.unique(seg[seg >= 0], return_counts=True)
            per: dict[str, int] = {}
            for gid, n in zip(ids, counts):
                name = model.geom(int(gid)).name
                if "/" in name and name.split("/")[0].startswith("fx_"):
                    per[name.split("/")[0]] = per.get(name.split("/")[0], 0) + int(n)
            cam = t["colour_T_world"][:2, 3]
            for f in t["site"].fixtures:
                n = per.get(f.name, 0)
                if n >= SEEN_PIXELS and math.dist(cam, f.xy) <= SEEN_RANGE_M and n > best.get(f.name, (0, 0))[1]:
                    best[f.name] = (k, n)
        return best

    def answer_text(self, observations) -> str:
        """The JSON a model would return for these frames (see ssp.observations.prompt)."""
        self.calls += 1
        rng = self.rng
        site = observations[0].truth["site"]
        seen = {name: v for name, v in self._in_view(observations).items() if rng.random() < P_NOTICE}
        by_kind = lambda kind: [(f, seen[f.name][0]) for f in site.fixtures if f.kind == kind and f.name in seen]
        ans = {i.id: {"id": i.id, "status": "not_seen", "note": "", "frame": None, "confidence": float(rng.uniform(0.7, 0.95))} for i in O.ITEMS}

        def put(item_id: str, status: str, frame: int, note: str) -> None:
            a = ans[item_id]
            if a["status"] == "problem" and status != "problem":
                return                                   # a problem seen in this batch is not overwritten
            a.update(status=status, frame=int(frame), note=note, confidence=float(rng.uniform(0.75, 0.97)))

        for f, k in by_kind("extinguisher"):
            put("EXTINGUISHER_PRESENT", "ok", k, "red extinguisher on the wall")
            put("EXTINGUISHER_ACCESS", "problem" if f.blocked else "ok", k, "big bag in front of it" if f.blocked else "free")
        for f, k in by_kind("exit_sign") + by_kind("exit_door"):
            put("ESCAPE_ROUTES_MARKED", "ok", k, "green exit sign")
        for f, k in by_kind("exit_door"):
            put("ESCAPE_ROUTES_FREE", "problem" if f.blocked else "ok", k, "pallets in front of the exit" if f.blocked else "exit free")
        for f, k in by_kind("first_aid"):
            put("FIRST_AID_KIT", "ok", k, "green box with white cross")
            put("FIRST_AID_NOTICE", "ok", k, "notice next to the kit")
        for f, k in by_kind("waste_pile"):
            put("NO_WASTE_ACCUMULATION", "problem", k, "pile of scrap on the floor")
        for f, k in by_kind("gas_bottle"):
            put("GAS_BOTTLES", "problem", k, "gas bottle standing unsecured")
        for a in ans.values():                           # the occasional wrong answer
            if a["status"] in ("not_seen", "ok") and rng.random() < P_FALSE_PROBLEM:
                a.update(status="problem", frame=0, note="looks wrong", confidence=float(rng.uniform(0.4, 0.9)))
        urgent = []
        if rng.random() < P_FALSE_URGENT:
            kind = str(rng.choice(list(O.URGENT_KINDS)))
            urgent.append({"kind": kind, "note": "not sure", "frame": 0, "confidence": float(rng.uniform(0.3, 0.9))})
        return json.dumps({"items": list(ans.values()), "urgent": urgent, "person_present": False})

    def extinguisher_stickers(self, observations) -> list[tuple[bool, str, int]]:
        """(overdue?, fixture name, frame index) for extinguishers whose label is in view large
        enough to read. Stand-in for running the label reader on a crop of the extinguisher."""
        out = []
        for k, obs in enumerate(observations):
            t = obs.truth
            seg, model = t["segmentation"], t["model"]
            for f in t["site"].fixtures:
                if f.kind != "extinguisher":
                    continue
                gid = model.geom(f"{f.name}/label").id
                if int((seg == gid).sum()) >= 600 and self.rng.random() < P_NOTICE:      # about 1 m away
                    out.append((f.overdue, f.name, k))
        return out
