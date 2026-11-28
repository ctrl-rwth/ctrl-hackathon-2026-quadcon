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
EVIDENCE_MARGIN_PX = 5      # a box nearer than this to the image border is taken as cut off
EVIDENCE_SAME_SIZE = 0.9    # boxes with at least this share of the largest area count as "the largest". CONFIRM
STOOL_MAX_HEIGHT_M = 1.0    # lower than this is a step stool
STEP_MIN_VIEWS = 2          # views that must show two halves. CONFIRM
LEAN_MIN_VIEWS = 3          # views that must show one half at a wall. CONFIRM
STEP_MERGE_M = 1.5          # two tracks of one two-sided ladder are at most this far apart. CONFIRM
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
    whole: bool | None = None                    # the box lies inside the image by EVIDENCE_MARGIN_PX on every side
    sharpness: float | None = None               # variance of the Laplacian of the grey box: larger = sharper
    cut_sides: int | None = None                 # how many sides of the box are at the image border (0 = whole)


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
        """The sighting to show as the evidence photo: the ladder whole in the picture, as large
        as possible, and of the largest ones the sharpest (pick_evidence). If no picture shows it
        whole: the same among those cut off on the fewest sides (`full_view` is then False).
        If nobody rated the sightings: confident, and from 1.5-3.5 m if there is one."""
        rated = [s for s in self.sightings if s.whole is not None]
        if rated:
            fewest = min(0 if s.whole else (s.cut_sides or 1) for s in rated)
            pool = [s for s in rated if (0 if s.whole else (s.cut_sides or 1)) == fewest]
            return pick_evidence([((s.box[2] - s.box[0]) * (s.box[3] - s.box[1]), s.sharpness or 0.0, s) for s in pool])

        def score(s: Sighting) -> float:
            r = s.range_m or 9.0
            return s.conf - 0.15 * abs(r - 2.4)
        return max(self.sightings, key=score)

    @property
    def full_view(self) -> bool | None:
        """Does any picture show the ladder whole? None = the sightings were not rated."""
        rated = [s.whole for s in self.sightings if s.whole is not None]
        return any(rated) if rated else None

    def shape(self) -> tuple[str, str]:
        """("leaning" | "step" | "stool" | "unknown", why) from the geometry of the close views.

        stool    lower than STOOL_MAX_HEIGHT_M in the views that show its top
        step     two-sided in at least STEP_MIN_VIEWS views (ssp.geometry.ladder_shape)
        leaning  never two-sided, and in at least LEAN_MIN_VIEWS views one half whose top is at a wall
        Anything else is unknown: "not seen to be two-sided" is not "leaning", because the far
        half of a two-sided ladder is easily hidden."""
        ms = [s.measurement for s in self.sightings if s.measurement is not None and s.measurement.valid]
        if len(ms) < 2:
            return "unknown", f"{len(ms)} close views with a measurement"
        tops = [s.measurement.top_height_m for s in self.sightings if s.measurement is not None and s.measurement.valid
                and s.measurement.top_height_m is not None and s.whole is not False]
        shapes = [m.shape for m in ms if m.shape is not None]
        two = [sh for sh in shapes if sh.a_frame]
        one = [sh for sh in shapes if sh.a_frame is False]
        if tops and float(np.median(tops)) < STOOL_MAX_HEIGHT_M:
            return "stool", f"top at {float(np.median(tops)):.2f} m in {len(tops)} views"
        if len(two) >= STEP_MIN_VIEWS:
            return "step", f"two-sided in {len(two)} of {len(ms)} views: {two[0].why}"
        if not two and len(one) >= LEAN_MIN_VIEWS:
            return "leaning", f"one half at a wall in {len(one)} of {len(ms)} views: {one[0].why}"
        return "unknown", f"two-sided in {len(two)}, leaning at a wall in {len(one)} of {len(ms)} views"

    def footprint_m(self) -> float:
        """Radius of the floor area the ladder may stand on: half its extent at the feet (its
        width, or for a two-sided one the distance between its two halves), plus how uncertain
        a position is at the range it was seen from."""
        shapes = [s.measurement.shape for s in self.sightings if s.measurement is not None and s.measurement.shape is not None]
        widths = [sh.width_low_m for sh in shapes if sh.width_low_m is not None]
        gaps = [sh.back_gap_m for sh in shapes if sh.a_frame and sh.back_gap_m is not None]
        extent = max(float(np.median(widths)) if widths else 0.0, float(np.median(gaps)) if gaps else 0.0)
        ranges = [s.range_m for s in self.sightings if s.range_m]
        return max(0.4, 0.5 * extent) + MERGE_RADIUS_PER_M * (float(np.median(ranges)) if ranges else 0.0)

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


def pick_evidence(candidates: list[tuple[float, float, object]]):
    """(box area, sharpness, thing) -> the thing to show: the largest box, and among the boxes
    of nearly that size (EVIDENCE_SAME_SIZE of its area) the sharpest."""
    largest = max(c[0] for c in candidates)
    return max((c for c in candidates if c[0] >= EVIDENCE_SAME_SIZE * largest), key=lambda c: c[1])[2]


def merge_two_sided(tracks: list[Track], kind_of=None) -> list[Track]:
    """Two tracks of one two-sided ladder -> one. Seen from the front and from the side, a
    two-sided ladder's foot is put in two places further apart than the tracker's merge radius.

    Merged if: both are of type "step", their positions are at most STEP_MERGE_M apart, their
    footprints overlap, and no frame shows both (two ladders side by side are seen together in
    some frame; one ladder never is). The larger track keeps its number.
    Fails when: two step ladders stand within STEP_MERGE_M and are never in one picture (merged
    into one: a ladder is lost), or one side's views do not show it to be two-sided (not merged)."""
    out = [Track(t.track_id, list(t.sightings)) for t in tracks]
    merged = True
    while merged:
        merged = False
        kinds = {t.track_id: (kind_of(t) if kind_of is not None else t.shape()[0]) for t in out}      # kind_of: e.g. with the map
        pairs = sorted((math.dist(a.position, b.position), i, j) for i, a in enumerate(out) for j, b in enumerate(out) if i < j)
        for d, i, j in pairs:
            a, b = out[i], out[j]
            if kinds[a.track_id] != "step" or kinds[b.track_id] != "step" or d > STEP_MERGE_M or d >= a.footprint_m() + b.footprint_m():
                continue
            if {s.frame for s in a.sightings} & {s.frame for s in b.sightings}:
                continue
            big, small = (a, b) if len(a.sightings) >= len(b.sightings) else (b, a)
            big.sightings.extend(small.sightings)
            big.merged_from = getattr(big, "merged_from", []) + [small.track_id]
            out.remove(small)
            merged = True
            break
    return out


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
