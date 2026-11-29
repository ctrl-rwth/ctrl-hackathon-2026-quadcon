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
# "One box where two were expected" (merge_two_sided, second rule). Set by reasoning before the
# rule was run on a bag, and not changed afterwards:
VIEW_HALF_DEG = 35.0        # a place this far from the optical axis is "in the picture". The colour camera
                            # sees 45 deg to each side; 10 deg are left off because a ladder at the image
                            # border is cut and may not get a box. CONFIRM
SEEN_ALONE_MIN = 3          # frames in which one track got a box while the other one's place was in the
                            # picture and got none. CONFIRM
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
    robot_yaw: float | None = None               # map direction (rad) the camera looked in for this sighting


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

    def extent_m(self) -> float:
        """The ladder's extent at the feet as this track measured it: its width, or for a
        two-sided one the distance between its two halves (median over the views). 0 if unknown."""
        shapes = [s.measurement.shape for s in self.sightings if s.measurement is not None and s.measurement.shape is not None]
        widths = [sh.width_low_m for sh in shapes if sh.width_low_m is not None]
        gaps = [sh.back_gap_m for sh in shapes if sh.a_frame and sh.back_gap_m is not None]
        return max(float(np.median(widths)) if widths else 0.0, float(np.median(gaps)) if gaps else 0.0)

    def position_uncertainty_m(self) -> float:
        """How uncertain a position is at the range the ladder was seen from."""
        ranges = [s.range_m for s in self.sightings if s.range_m]
        return MERGE_RADIUS_PER_M * (float(np.median(ranges)) if ranges else 0.0)

    def footprint_m(self, extent_m: float | None = None) -> float:
        """Radius of the floor area the ladder may stand on: half its extent at the feet (its
        width, or for a two-sided one the distance between its two halves), plus how uncertain
        a position is at the range it was seen from. extent_m: use this extent instead of the
        track's own (see same_ladder_reach)."""
        return max(0.4, 0.5 * (self.extent_m() if extent_m is None else extent_m)) + self.position_uncertainty_m()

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


def same_ladder_reach(a: Track, b: Track) -> float:
    """How far apart two tracks of ONE two-sided ladder can be: one track at the foot of each
    half is the full distance between the halves apart, plus both position uncertainties.

    Both tracks are given the larger of the two measured extents. Before 29 Nov each used its
    own: the sum of two half-extents is the full extent only if both tracks measured the same
    ladder size, and the short track of a duplicate has few, cut-off views and measures too
    little. On conferenceRoomNew (all frames) the two tracks of the Layher step ladder are
    1.40 m apart; one measured 1.39 m between the halves (65 views), the other 0.46 m (4 views);
    the old sum was 1.38 m, 2 cm short, and the ladder was reported twice.
    Loosening this makes it easier to merge two real ladders that stand closer than one ladder
    is wide at the floor; the other conditions of merge_two_sided still have to hold."""
    extent = max(a.extent_m(), b.extent_m())
    return a.footprint_m(extent) + b.footprint_m(extent)


def expected_in_view(a: Track, b: Track) -> int:
    """In how many sightings of a the place of b was in the picture (within VIEW_HALF_DEG of the
    optical axis and no further than MAX_RANGE_FOR_TRACK_M). Sightings without a robot pose do not count."""
    n = 0
    bx, by = b.position
    for s in a.sightings:
        if s.robot_xy is None or s.robot_yaw is None:
            continue
        dx, dy = bx - s.robot_xy[0], by - s.robot_xy[1]
        off = abs((math.atan2(dy, dx) - s.robot_yaw + math.pi) % (2 * math.pi) - math.pi)
        if math.hypot(dx, dy) <= MAX_RANGE_FOR_TRACK_M and math.degrees(off) <= VIEW_HALF_DEG:
            n += 1
    return n


def seen_together(a: Track, b: Track) -> bool:
    """Is there a frame that shows both as two ladders? A frame in which both got a box, and at least
    one of the two boxes is whole in the picture (or was not rated: counted as whole).

    A frame in which BOTH boxes are cut by the image border does not count. Standing close to a
    two-sided ladder the camera sees its two halves as two leaning things joined only by the spreader
    straps, the top where they meet is above the picture, and the detector boxes each half: on tour3
    3 frames and on sensors_28nov_night 5 frames showed "both", every box cut by the border, and the one
    ladder stayed two records (looked at in out/walkby/_both.jpg).
    Fails when: two ladders stand within one ladder's reach of each other and every frame that shows
    both cuts both (then the rules of merge_two_sided decide alone)."""
    boxes_b = {s.frame: s for s in b.sightings}
    return any(s.frame in boxes_b and not (s.whole is False and boxes_b[s.frame].whole is False) for s in a.sightings)


def merge_two_sided(tracks: list[Track], kind_of=None) -> list[Track]:
    """Two tracks of one two-sided ladder -> one. Seen from the front and from the side, a
    two-sided ladder's foot is put in two places further apart than the tracker's merge radius.

    Always required: the two positions are nearer than one ladder can put them (same_ladder_reach),
    and no frame shows both as two ladders (two ladders side by side are seen together in some
    frame; one ladder is not, except as two halves cut by the image border: seen_together).
    Then one of two rules:

    1. Both are of type "step" and their positions are at most STEP_MERGE_M apart.
    2. One box where two were expected: each is "step" or "unknown" (until 29 Nov 03:00 one of
       them had to be "step"; on the bag all_20261128_214907 a step ladder seen from 2.2 to 2.5 m
       was two tracks of kind "unknown", because no view showed two halves), and there
       are at least SEEN_ALONE_MIN frames in which one of the two got a box while the place of
       the other was in the picture and got none (expected_in_view). Two ladders standing there
       would have been boxed together in some of those frames.
       The first version asked for SEEN_ALONE_MIN frames in BOTH directions. On the bag it did
       not merge: the duplicate track has 4 sightings (boxes cut by the image border), 1 of them
       with the other place in view, against 47 of 49 the other way round. A duplicate is
       typically the small track, so asking it for the evidence defeats the rule; one direction
       is the evidence. This was changed after seeing those counts; the two numbers were not.
       Why it was added (29 Nov): on the bag ladderWithSticker the tall two-sided ladder was two
       records. Its halves stand 1.58 m apart at the floor (over STEP_MERGE_M, a guess that fits
       a 2 m ladder), and one track showed both halves in only 1 of 14 views ("unknown").

    The larger track keeps its number.
    Fails when: two ladders stand within each other's footprint and the detector never boxes
    both in one frame, e.g. one hides the other from every viewpoint of the walk (merged into
    one: a ladder is lost); or one side's views do not show the ladder to be two-sided and the
    walk has too few frames with both places in view (not merged: reported twice)."""
    out = [Track(t.track_id, list(t.sightings)) for t in tracks]
    merged = True
    while merged:
        merged = False
        kinds = {t.track_id: (kind_of(t) if kind_of is not None else t.shape()[0]) for t in out}      # kind_of: e.g. with the map
        pairs = sorted((math.dist(a.position, b.position), i, j) for i, a in enumerate(out) for j, b in enumerate(out) if i < j)
        for d, i, j in pairs:
            a, b = out[i], out[j]
            ka, kb = kinds[a.track_id], kinds[b.track_id]
            if d >= same_ladder_reach(a, b):
                continue
            if seen_together(a, b):
                continue
            both_step_and_near = ka == "step" and kb == "step" and d <= STEP_MERGE_M
            one_box_where_two_were_expected = ({ka, kb} <= {"step", "unknown"}
                                               and max(expected_in_view(a, b), expected_in_view(b, a)) >= SEEN_ALONE_MIN)
            if not (both_step_and_near or one_box_where_two_were_expected):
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
        self.known_ladders: set[int] = set()      # see _is_column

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
        return [t for t in self.tracks if len(t.sightings) >= min_sightings and not self._is_column(t)]

    def rejected_as_vertical(self, min_sightings: int = MIN_SIGHTINGS) -> list[Track]:
        return [t for t in self.tracks if len(t.sightings) >= min_sightings and self._is_column(t)]

    def _is_column(self, t: Track) -> bool:
        """Vertical and narrow in every close view, and nothing else says it is a ladder.
        known_ladders: track ids with other evidence (an inspection label was found on it: a column
        carries none). A ladder standing folded and upright is vertical and narrow too."""
        return t.vertical_structure() and t.track_id not in self.known_ladders
