"""Sightings of ladders in single frames -> one track per ladder.

A sighting is a detector box with, where depth allowed it, the ladder's position on the map.
Two sightings belong to the same ladder if their positions are close. That is all: no
appearance, no motion model. It works because ladders do not move and the map is small.

Limits: without a pose (no odometry) there is no position and nothing is merged. Two ladders
standing closer together than the merge radius become one track. A two-sided ladder seen from
two sides gives positions up to half its depth apart (each side sees its own half), which is why
the radius is not smaller.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

MERGE_RADIUS_M = 0.8        # CONFIRM
MERGE_RADIUS_PER_M = 0.10   # the position of a far ladder is less certain: grow the radius with range
MAX_RANGE_FOR_TRACK_M = 5.0
MIN_SIGHTINGS = 3           # a track with fewer sightings is not reported as a ladder. CONFIRM
# A column, a door frame or a wall end: it measures vertical in every close view AND it is
# narrow. Steepness alone is not enough: a two-sided ladder seen from the side also measures
# vertical (the near pair of rails lies in a vertical plane), but there it is a metre wide. CONFIRM
VERTICAL_DEG = 86.0
VERTICAL_MAX_WIDTH_M = 0.55


@dataclass
class Sighting:
    frame: str
    stamp: float
    box: tuple[float, float, float, float]
    conf: float
    position: tuple[float, float] | None        # map frame
    range_m: float | None
    measurement: object | None = None            # ssp.geometry.SceneMeasurement
    robot_xy: tuple[float, float] | None = None
    facing: float | None = None                  # map direction (rad) the ladder's flat side faces, towards the robot


@dataclass
class Track:
    track_id: int
    sightings: list[Sighting] = field(default_factory=list)

    @property
    def position(self) -> tuple[float, float]:
        """Median of the positions, nearer sightings first: at most the 15 nearest count."""
        s = sorted((s for s in self.sightings if s.position is not None), key=lambda s: s.range_m or 99.0)[:15]
        p = np.array([q.position for q in s])
        return float(np.median(p[:, 0])), float(np.median(p[:, 1]))

    @property
    def best(self) -> Sighting:
        """The sighting to show as the overview photo: confident, and from 1.5-3.5 m if there is one."""
        def score(s: Sighting) -> float:
            r = s.range_m or 9.0
            return s.conf - 0.15 * abs(r - 2.4)
        return max(self.sightings, key=score)

    def seen_from(self) -> tuple[float, float] | None:
        """Where the robot stood for the best sighting."""
        return self.best.robot_xy

    def view_directions(self, sector_deg: float = 45.0, limit: int = 3) -> list[float]:
        """Directions (rad, from the ladder outwards) from which the robot has actually seen it,
        best first. A viewpoint along one of them is known to have a free line of sight."""
        px, py = self.position
        score: dict[int, float] = {}
        angle: dict[int, list[float]] = {}
        for s in self.sightings:
            if s.robot_xy is None or s.position is None:
                continue
            a = math.atan2(s.robot_xy[1] - py, s.robot_xy[0] - px)
            k = int(round(math.degrees(a) / sector_deg))
            score[k] = score.get(k, 0.0) + s.conf
            angle.setdefault(k, []).append(a)
        out = []
        for k in sorted(score, key=score.get, reverse=True)[:limit]:
            out.append(math.atan2(sum(math.sin(a) for a in angle[k]), sum(math.cos(a) for a in angle[k])))
        return out

    def facing(self) -> float | None:
        """Direction the ladder's labelled side faces (rad, map frame): the mean of the plane
        normals measured from close by. A label on a rail is read best from straight in front."""
        f = [(s.facing, s.conf) for s in self.sightings if s.facing is not None and (s.range_m or 9.0) <= 3.0]
        if len(f) < 2:
            return None
        return math.atan2(sum(c * math.sin(a) for a, c in f), sum(c * math.cos(a) for a, c in f))

    def vertical_structure(self) -> bool:
        """True only if every close measurement says "vertical and narrow" and there are at
        least two of them. When in doubt it is a ladder: a record too many costs a look, a
        ladder dropped here is a ladder not inspected."""
        ms = [s.measurement for s in self.sightings
              if s.measurement is not None and s.measurement.valid and s.measurement.angle_deg is not None
              and (s.measurement.sigma_deg or 99.0) < 5.0]
        if len(ms) < 2:
            return False
        return all(m.angle_deg >= VERTICAL_DEG and (getattr(m, "width_m", None) or 9.0) <= VERTICAL_MAX_WIDTH_M for m in ms)

    def evidence(self) -> tuple[int, float]:
        """(number of sightings, best detector confidence)."""
        return len(self.sightings), max(s.conf for s in self.sightings)


class Tracker:
    def __init__(self, merge_radius_m: float = MERGE_RADIUS_M):
        self.radius = merge_radius_m
        self.tracks: list[Track] = []
        self._next_track_id = 1

    def add(self, s: Sighting) -> Track | None:
        if s.position is None or (s.range_m or 0.0) > MAX_RANGE_FOR_TRACK_M:
            return None
        reach = self.radius + MERGE_RADIUS_PER_M * (s.range_m or 0.0)
        best, best_d = None, reach
        for t in self.tracks:
            d = math.dist(t.position, s.position)
            if d < best_d:
                best, best_d = t, d
        if best is None:
            best = Track(self._next_track_id)
            self._next_track_id += 1
            self.tracks.append(best)
        best.sightings.append(s)
        return best

    def nearest(self, xy: tuple[float, float], within_m: float = 1.2) -> Track | None:
        cands = [(math.dist(t.position, xy), t) for t in self.tracks if any(s.position for s in t.sightings)]
        cands = [c for c in cands if c[0] <= within_m]
        return min(cands, key=lambda c: c[0])[1] if cands else None

    def merge_close(self) -> None:
        """Positions settle as sightings come in; tracks that ended up on the same spot are one ladder."""
        merged = True
        while merged:
            merged = False
            for i, a in enumerate(self.tracks):
                for b in self.tracks[i + 1:]:
                    if math.dist(a.position, b.position) < self.radius or self._two_halves(a, b):
                        a.sightings.extend(b.sightings)
                        self.tracks.remove(b)
                        merged = True
                        break
                if merged:
                    break

    @staticmethod
    def _two_halves(a: Track, b: Track, max_gap_m: float = 1.4) -> bool:
        """A two-sided ladder seen from both sides gives two tracks, one per half, facing away
        from each other with each one standing behind the other."""
        fa, fb = a.facing(), b.facing()
        if fa is None or fb is None:
            return False
        ax, ay = a.position
        bx, by = b.position
        if math.hypot(bx - ax, by - ay) > max_gap_m:
            return False
        opposite = math.cos(fa - fb) < -0.5                                        # more than 120 deg apart
        b_behind_a = (bx - ax) * math.cos(fa) + (by - ay) * math.sin(fa) < -0.2
        a_behind_b = (ax - bx) * math.cos(fb) + (ay - by) * math.sin(fb) < -0.2
        return opposite and b_behind_a and a_behind_b

    def confirmed(self, min_sightings: int = MIN_SIGHTINGS) -> list[Track]:
        self.merge_close()
        return [t for t in self.tracks if len(t.sightings) >= min_sightings and not t.vertical_structure()]

    def rejected_as_vertical(self, min_sightings: int = MIN_SIGHTINGS) -> list[Track]:
        return [t for t in self.tracks if len(t.sightings) >= min_sightings and t.vertical_structure()]
