"""The patrol pipeline: observations in, one LadderRecord per ladder out.

    observe(obs)      detect ladders in the frame, measure each one (position, angle, base
                      height) and add the sightings to the tracker
    add_label(...)    what the label reader found for a track
    add_items(...)    what the item inspector found for a track
    records(...)      one record per confirmed track, ready for outputs.write_all (Java protocol)

The pipeline does not know where its observations come from (ssp/interfaces.py) and it does
not drive the robot. Whoever drives decides when to call `observe` and where to go for a label
close-up; `sim/mission.py` does that in simulation, a recording just plays its frames.

Three parts are behind small interfaces because they depend on a model we may not have:
the detector (ssp/detector.py), the label reader and the item inspector (below). Without a
reader the sticker stays "not seen", without an inspector every item stays "not assessed";
both give PLEASE_CHECK, never OK.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from . import checklist as C
from . import geometry as G
from . import items as item_rules
from .floor import Floor, FloorTracker
from .interfaces import Observation
from .record import DEFECT, OK, SETUP_LEANING, SETUP_STANDING, UNCERTAIN, Angle, Check, LadderRecord, Sticker
from . import maptype
from .tracker import EVIDENCE_MARGIN_PX, Sighting, Track, Tracker, merge_two_sided

# A track below either of these is still reported (a ladder too few is worse than a record too
# many) but the record says that it may not be a ladder. CONFIRM
# Views of one ladder that differ by more than this (and by more than three times their
# uncertainty) do not describe the same thing: one of the boxes was around something else, for
# example a shelf next to the ladder. Then no angle is reported at all.
# Not smaller: on the organisers' bag the views of one two-sided ladder spread over 6 deg
# (64 to 70), because its two halves stand at different angles. CONFIRM
ANGLE_DISAGREE_DEG = 10.0
# An angle from one view has nothing to be checked against: its uncertainty is doubled. In
# simulation the only angle outside its stated uncertainty came from a single view (5 deg off,
# stated 3 deg). CONFIRM
SINGLE_VIEW_SIGMA_FACTOR = 2.0
# A checklist item counts as passed if this many independent looks (different photos) say so.
# 1 = one look is enough: the team's decision (28 Nov), so that the Java protocol is the only
# place that turns an "ok" into a doubt. It was 2: in simulation a ladder with rust on its
# fittings was marked OK after a single look that missed the rust. Raise it again to get that
# caution back; fuse_items and the mission (ssp/mission.py) both follow this number. CONFIRM
MIN_OK_LOOKS = 1
WEAK_SIGHTINGS = 6
WEAK_CONFIDENCE = 0.65
LEANING_FAMILY = ("leaning", "extension", "rope", "sectional")
STANDING_FAMILY = ("step", "platform", "stool")


@dataclass
class LabelReading:
    sticker: Sticker
    inventory_number: str | None = None
    manufacturer: str | None = None
    article_number: str | None = None
    ladder_type: str | None = None
    material: str | None = None
    rung_count: int | None = None
    length_m: float | None = None
    label_width_px: float | None = None
    note: str = ""


@dataclass
class Appearance:
    """What the ladder looks like, from whoever looked at whole-ladder pictures."""
    ladder_type: str | None = None
    material: str | None = None
    rung_count: int | None = None
    setup: str | None = None


class LabelReader(Protocol):
    def locate(self, obs: Observation) -> list[tuple[float, float, float]]:
        """Labels in view: (u, v, visible area in pixels) each."""
    def read(self, obs: Observation) -> LabelReading | None:
        """Read the label nearest to the image centre. None if no label is in view."""


class Inspector(Protocol):
    def inspect(self, views: list[tuple[Observation, tuple]]) -> tuple[dict[str, Check], Appearance]:
        """views: (observation, box of the ladder in it). Returns a Check per checklist item id."""


@dataclass
class _Findings:
    readings: list[tuple[LabelReading, str]] = field(default_factory=list)     # (reading, photo)
    looks: list[dict[str, Check]] = field(default_factory=list)                # one dict per independent look at the ladder
    appearances: list[Appearance] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


STILL_SPEED_M_S = 0.05           # slower than this over STILL_OVER_S counts as standing. CONFIRM
STILL_TURN_RAD_S = 0.05          # and turning slower than this (about 3 deg/s). CONFIRM
STILL_OVER_S = 0.5               # the pose is compared with the one this long ago: frames come faster than poses


class FrameSampler:
    """Which frames of a recording the detector looks at: every `every`-th while the robot moves,
    every one while it stands still.

    Why: a slow detector cannot see every frame, and between two frames of a walking robot
    little changes. A robot that stands is looking at something, usually a ladder: those are
    the sharp frames, worth all of them.
    Standing still is read from the poses: moved less than STILL_SPEED_M_S * dt and turned less
    than STILL_TURN_RAD_S * dt since the pose at least STILL_OVER_S ago. Without a pose, or
    before that much time has passed, the robot counts as moving.
    Fails when: the odometry drifts while the robot stands (then nothing counts as standing and
    only every `every`-th frame is used, which is the safe side), or creeps slower than the limit."""

    def __init__(self, every: int = 3):
        self.every = max(1, every)
        self.seen = self.used = self.standing = 0
        self._poses: list[tuple[float, float, float, float]] = []      # stamp, x, y, yaw

    def still(self, obs: Observation) -> bool:
        if obs.pose is None:
            self._poses.clear()
            return False
        self._poses.append((obs.stamp, *obs.pose))
        while len(self._poses) > 1 and obs.stamp - self._poses[1][0] >= STILL_OVER_S:
            self._poses.pop(0)                                         # keep the newest pose that is old enough
        t, x, y, yaw = self._poses[0]
        dt = obs.stamp - t
        if dt < STILL_OVER_S:
            return False
        turn = abs((obs.pose[2] - yaw + math.pi) % (2 * math.pi) - math.pi)
        return math.hypot(obs.pose[0] - x, obs.pose[1] - y) < STILL_SPEED_M_S * dt and turn < STILL_TURN_RAD_S * dt

    def use(self, obs: Observation) -> bool:
        still = self.still(obs)
        take = still or self.seen % self.every == 0
        self.seen += 1
        self.used += int(take)
        self.standing += int(still)
        return take


def camera_point_to_ground(p: np.ndarray, floor: Floor) -> tuple[float, float, float]:
    """A point in the camera's optical frame -> (metres ahead, metres to the left, height above the floor)."""
    side, ahead = G._horizontal_axes(np.asarray(floor.normal, float))
    return float(p @ ahead), float(p @ side), float(floor.height(p[None, :])[0])


class Patrol:
    def __init__(self, detector, out_dir: str | Path, min_conf: float = 0.25, max_blur_rate: float = 0.6,
                 anonymiser=None, min_sightings: int | None = None):
        """anonymiser: object with anonymise(rgb) -> (rgb, person_seen), e.g. ssp.privacy.PersonDetector.
        If given, every photo kept as evidence has people made unrecognisable first."""
        self.detector = detector
        self.anonymiser = anonymiser
        self.photos_with_people = 0
        self.out = Path(out_dir)
        self.photo_dir = self.out / "photos"
        self.photo_dir.mkdir(parents=True, exist_ok=True)
        self.min_conf = min_conf
        self.max_blur_rate = max_blur_rate          # rad/s: frames taken while turning faster are not measured
        self.tracker = Tracker()
        self.floors = FloorTracker()
        self.findings: dict[int, _Findings] = {}
        self.frames_seen = 0
        self.boxes_seen = 0
        self.last_floor: Floor | None = None
        # Sightings a track needs to become a record (default: ssp.tracker.MIN_SIGHTINGS). A recording
        # is looked at once and nobody goes back: there 2 is used, with a note, so that no ladder is
        # dropped silently.
        self.min_sightings = min_sightings
        self.map_points: np.ndarray | None = None   # the LiDAR map (ssp.maptype.scan_map), if there is one: for the kind of ladder
        self.merged_notes: dict[int, str] = {}      # record number -> which tracks became one (not a doubt: for the run's report)
        self.photos_person_in_ladder_box: set[str] = set()   # evidence photos where a person overlaps a ladder's box (only the head is pixelated there)

    # ------------------------------------------------------------------ observing
    def save_photo(self, obs: Observation, suffix: str = "", keep: list | None = None) -> str:
        """keep: boxes that are not pixelated (the ladders in this frame), see ssp.privacy.blur_regions."""
        import cv2
        name = f"{obs.name}{suffix}.jpg"
        image = obs.colour
        if self.anonymiser is not None:
            image, seen = self.anonymiser.anonymise(image, keep=keep) if keep else self.anonymiser.anonymise(image)
            if keep and getattr(self.anonymiser, "last_person_in_kept_box", False):
                self.photos_person_in_ladder_box.add(name)
            self.photos_with_people += int(seen)
        cv2.imwrite(str(self.photo_dir / name), cv2.cvtColor(image, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
        return name

    @staticmethod
    def box_quality(rgb: np.ndarray, box: tuple) -> tuple[bool, float | None, int]:
        """(the box is whole in the picture, how sharp the picture is inside it, on how many
        sides the box is at the border) for the choice of the evidence photo."""
        import cv2
        h, w = rgb.shape[:2]
        e = EVIDENCE_MARGIN_PX
        cut = int(box[0] < e) + int(box[1] < e) + int(box[2] > w - e) + int(box[3] > h - e)
        whole = cut == 0
        x0, y0, x1, y1 = (int(round(v)) for v in (max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])))
        if x1 - x0 < 3 or y1 - y0 < 3:
            return bool(whole), None, cut
        grey = cv2.cvtColor(np.ascontiguousarray(rgb[y0:y1, x0:x1]), cv2.COLOR_RGB2GRAY)
        return bool(whole), float(cv2.Laplacian(grey, cv2.CV_64F).var()), cut

    def measure_box(self, obs: Observation, box: tuple, floor: Floor) -> G.SceneMeasurement | None:
        if obs.depth is None:
            return None
        points = G.points_in_box(obs.depth, box, obs.colour_k, grow=0.2)
        m = G.measure_scene(points, floor, max_range_m=6.5, core=G.in_box(points, box, obs.colour_k),
                            sample_area=G.box_sample_area(obs.depth.shape, box, obs.colour_k, grow=0.2),
                            top_cut=box[1] < EVIDENCE_MARGIN_PX)
        if m.range_m is not None and m.range_m > G.MAX_MEASURE_RANGE_M:
            # Good enough to say where the ladder is, not to say how it stands.
            m.valid, m.angle_deg, m.sigma_deg, m.base_height_m, m.stands_on_slab = False, None, None, None, False
            m.why_invalid = m.why_invalid or f"too far for a reliable measurement ({m.range_m:.1f} m)"
        return m

    def observe(self, obs: Observation) -> list[Sighting]:
        """Detect and measure the ladders in one frame. Returns the sightings that joined a track."""
        self.frames_seen += 1
        floor = self.floors.update(obs.depth, obs.colour_k) if obs.depth is not None else None
        self.last_floor = floor
        blurred = abs(obs.yaw_rate) > self.max_blur_rate
        out, photo = [], None
        dets = [d for d in self.detector.detect(obs.colour) if d.conf >= self.min_conf]
        ladder_boxes = [tuple(d.box) for d in dets]      # never pixelated: a person box over a rail blurred the label
        for det in dets:
            self.boxes_seen += 1
            m = self.measure_box(obs, det.box, floor) if floor is not None and not blurred else None
            position = rng = facing = None
            if m is not None and m.foot_xyz is not None:
                ahead, left, _ = camera_point_to_ground(np.asarray(m.foot_xyz, float), floor)
                position, rng = obs.to_map(ahead, left), m.range_m
                if m.normal_xyz is not None and obs.pose is not None:
                    side, fwd = G._horizontal_axes(np.asarray(floor.normal, float))
                    facing = obs.pose[2] + math.atan2(float(m.normal_xyz @ side), float(m.normal_xyz @ fwd))
            s = Sighting(obs.name, obs.stamp, det.box, det.conf, position, rng, m,
                         robot_xy=(obs.pose[0], obs.pose[1]) if obs.pose else None, facing=facing,
                         robot_yaw=obs.pose[2] if obs.pose else None)
            s.whole, s.sharpness, s.cut_sides = self.box_quality(obs.colour, det.box)
            if self.tracker.add(s) is not None:
                out.append(s)
                photo = photo or self.save_photo(obs, keep=ladder_boxes)
        return out

    def tracks(self) -> list[Track]:
        """The confirmed tracks, the two tracks of a two-sided ladder seen from two sides as one."""
        confirmed = self.tracker.confirmed() if self.min_sightings is None else self.tracker.confirmed(self.min_sightings)
        return merge_two_sided(confirmed, kind_of=lambda t: maptype.kind(t, self.map_points)[0])

    def seen_once(self) -> list[Track]:
        """Tracks that are not records because they were seen too rarely: to be listed, never dropped silently."""
        kept = {t.track_id for t in self.tracks()} | {m for t in self.tracks() for m in getattr(t, "merged_from", [])}
        return [t for t in self.tracker.tracks if t.track_id not in kept and not t.vertical_structure()]

    def findings_for(self, track: Track) -> _Findings:
        return self.findings.setdefault(track.track_id, _Findings())

    def add_label(self, track: Track, reading: LabelReading, photo: str) -> None:
        self.findings_for(track).readings.append((reading, photo))

    def add_items(self, track: Track, items: dict[str, Check], appearance: Appearance) -> None:
        """One independent look at the ladder's condition: made from photos no other look used."""
        f = self.findings_for(track)
        if items:
            f.looks.append(items)
        f.appearances.append(appearance)

    def note(self, track: Track, text: str) -> None:
        self.findings_for(track).notes.append(text)

    # ------------------------------------------------------------------ fusing
    @staticmethod
    def fuse_angle(track: Track) -> Angle:
        """Best estimate of the leaning angle from all near sightings. The uncertainty is the
        best single sighting's: most of it is systematic and does not average away.

        Views that contradict each other give no angle (and `view` says so). Picking the
        majority would be right most of the time, but a wrong pick could turn "too steep" into
        "fine", so the decision is left to a person."""
        ms = [(s, s.measurement) for s in track.sightings
              if s.measurement is not None and s.measurement.valid and s.measurement.angle_deg is not None]
        if not ms:
            return Angle()
        s_min = min(m.sigma_deg for _, m in ms)
        use = [(s, m) for s, m in ms if m.sigma_deg <= max(2.0 * s_min, s_min + 1.0)]
        angles = np.array([m.angle_deg for _, m in use])
        if angles.max() - angles.min() > max(ANGLE_DISAGREE_DEG, 3.0 * s_min):
            return Angle(view=f"{len(use)} views disagree ({angles.min():.0f} to {angles.max():.0f} deg)")
        w = np.array([1.0 / m.sigma_deg ** 2 for _, m in use])
        value = float((w * angles).sum() / w.sum())
        best = min(use, key=lambda sm: sm[1].sigma_deg)[0]
        if len(use) == 1:
            s_min *= SINGLE_VIEW_SIGMA_FACTOR      # nothing to check it against
        return Angle(value_deg=value, sigma_deg=float(s_min), n_points=int(sum(m.n_points for _, m in use)),
                     view=f"{len(use)} views", evidence=[f"{best.frame}.jpg"])

    @staticmethod
    def fuse_items(looks: list[dict[str, Check]]) -> dict[str, Check]:
        """One Check per checklist item from several independent looks.

        defect     any look reports one: the most confident report is kept. A look that saw
                   nothing does not cancel it.
        ok         at least MIN_OK_LOOKS looks say ok. The confidence is that of the weakest of
                   the best MIN_OK_LOOKS, so each of them has to clear the decision threshold;
                   the evidence is the photos of all of them.
        uncertain  "ok" in fewer looks than that.
        Anything else (uncertain, not assessed) is passed on as the first look reported it."""
        out: dict[str, Check] = {}
        for item_id in dict.fromkeys(k for look in looks for k in look):
            checks = [look[item_id] for look in looks if item_id in look]
            defects = [c for c in checks if c.status == DEFECT]
            reported_ok = sorted((c for c in checks if c.status == OK), key=lambda c: -(c.confidence or 0.0))
            oks = []
            used_photos = set()
            for check in reported_ok:
                if check.evidence and used_photos.isdisjoint(check.evidence):
                    oks.append(check)
                    used_photos.update(check.evidence)
            if defects:
                out[item_id] = max(defects, key=lambda c: 1.0 if c.confidence is None else c.confidence)
            elif len(oks) >= MIN_OK_LOOKS:
                used = oks[:MIN_OK_LOOKS]
                out[item_id] = Check(OK, "", used[-1].confidence, sorted({e for c in used for e in c.evidence}), used[0].source)
            elif oks:                                # only reached with MIN_OK_LOOKS > 1
                out[item_id] = Check(UNCERTAIN, f"no defect seen in {len(oks)} look; {MIN_OK_LOOKS} independent looks are needed",
                                     oks[0].confidence, list(oks[0].evidence), oks[0].source)
            elif reported_ok:
                out[item_id] = Check(UNCERTAIN, "positive finding has no photo", source=reported_ok[0].source)
            else:
                out[item_id] = checks[0]
        return out

    @staticmethod
    def fuse_appearance(looks: list[Appearance]) -> tuple[Appearance, list[str]]:
        """A field is kept if no two looks contradict each other on it; otherwise it stays open."""
        out, notes = Appearance(), []
        for name in ("ladder_type", "material", "rung_count", "setup"):
            values = {getattr(a, name) for a in looks if getattr(a, name) is not None}
            if len(values) == 1:
                setattr(out, name, values.pop())
            elif values:
                notes.append(f"{name.replace('_', ' ')}: looks disagree ({', '.join(str(v) for v in sorted(values, key=str))})")
        return out, notes

    @staticmethod
    def fuse_base(track: Track) -> tuple[float | None, str]:
        """Feet above the floor. A raised surface seen even once outweighs "on the floor" unless
        the floor was seen clearly three times; two contradicting answers give no answer.

        "On the floor" also needs that no view saw something wide or level at the base. A pallet
        looks like floor contact from where only its narrow side is in view: in simulation five
        such views said "floor" while five others said "something 0.6 to 1.2 m wide down there,
        cannot tell", and the ladder on a pallet was recorded as standing on the floor."""
        near = [s.measurement for s in track.sightings if s.measurement is not None and s.measurement.valid]
        slab = [m.base_height_m for m in near if m.stands_on_slab and m.base_height_m is not None]
        floor = sum(1 for m in near if not m.stands_on_slab and m.base_height_m == 0.0)
        doubt = sum(1 for m in near if m.base_doubt)
        if len(slab) >= 2 or (slab and floor < 3):
            return float(np.median(slab)), f"raised surface in {len(slab)} views, floor in {floor}"
        if floor >= 3 and not slab and not doubt:
            return 0.0, f"on the floor in {floor} views"
        if doubt and not slab:
            return None, f"floor contact in {floor} views, but something wide or level at the base in {doubt} (a pallet seen from the side?)"
        if slab:
            return None, f"contradicting views: raised surface in {len(slab)}, floor in {floor}"
        return None, f"feet seen on the floor in only {floor} views"

    @staticmethod
    def fuse_label(readings: list[tuple[LabelReading, str]]) -> tuple[LabelReading | None, list[str]]:
        """Two readings of the same label must agree on the date, otherwise it counts as not
        readable. Other fields are kept only where no two readings contradict each other."""
        if not readings:
            return None, []
        photos = [p for _, p in readings]
        stickers = [r.sticker for r, _ in readings]
        first = readings[0][0]
        out = LabelReading(Sticker(**{**first.sticker.__dict__, "evidence": photos}), label_width_px=first.label_width_px, note=first.note)
        dated = [s for s in stickers if s.readable and s.next_month and s.next_year]
        if dated:
            dates = {(s.next_year, s.next_month) for s in dated}
            if len(dates) > 1 or len(dated) < 2:
                why = "readings disagree" if len(dates) > 1 else "only one reading"
                out.sticker = Sticker(found=True, readable=False, evidence=photos)
                out.note = f"{why}: " + ", ".join(f"{m:02d}/{y}" for y, m in sorted(dates))
            else:
                best = min(dated, key=lambda s: s.confidence if s.confidence is not None else 0.0)
                out.sticker = Sticker(found=True, readable=True, next_month=best.next_month, next_year=best.next_year,
                                      grid_empty=False, dirty=False, confidence=best.confidence, evidence=photos)
        else:
            # No date in any reading: take the most informative state, and "dirty"/"torn"/"empty" only if no reading denies it.
            for flag in ("dirty", "torn", "grid_empty"):
                if any(getattr(s, flag) for s in stickers):
                    out.sticker = Sticker(found=True, readable=flag == "grid_empty", evidence=photos, **{flag: True})
                    break
            else:
                found = [s.found for s in stickers]
                out.sticker = Sticker(found=True if any(f for f in found) else (False if all(f is False for f in found) else None),
                                      readable=False if any(found) else None, evidence=photos)
        for name in ("inventory_number", "manufacturer", "article_number", "ladder_type", "material", "rung_count", "length_m"):
            values = {getattr(r, name) for r, _ in readings if getattr(r, name) is not None}
            setattr(out, name, values.pop() if len(values) == 1 else None)
        return out, photos

    # ------------------------------------------------------------------ records
    def records(self, location: str = "") -> list[LadderRecord]:
        out = []
        for n, track in enumerate(self.tracks(), start=1):
            f = self.findings_for(track)
            label, _ = self.fuse_label(f.readings)
            items = self.fuse_items(f.looks)
            appearance, disagreements = self.fuse_appearance(f.appearances)
            remarks = list(f.notes) + disagreements
            n_seen, best_conf = track.evidence()
            if n_seen == 2:
                remarks.append("seen twice only")
            if n_seen < WEAK_SIGHTINGS or best_conf < WEAK_CONFIDENCE:
                remarks.append(f"seen only {n_seen} times, detector confidence at most {best_conf:.2f}: may not be a ladder")
            close = [s.measurement for s in track.sightings if s.measurement is not None and s.measurement.valid
                     and s.measurement.fill is not None]
            solid = sum(1 for m in close if m.fill >= G.SOLID_FILL)
            if solid and 2 * solid >= len(close):
                remarks.append(f"in {solid} of {len(close)} close views the nearest thing in the box was a surface without gaps: "
                               "something stands in front of the ladder, or this is not a ladder")
            # Type and material: label and appearance must not contradict each other.
            def agree(a, b, what):
                if a and b and a != b:
                    remarks.append(f"{what}: label says {a}, picture says {b}")
                    return None
                return a or b
            # The kind of ladder: what the label and a look at the picture say, otherwise what the
            # geometry shows. A leaning angle is only looked at for a ladder known to lean.
            shape, shape_why = maptype.kind(track, self.map_points)
            ladder_type = agree(label.ladder_type if label else None, appearance.ladder_type, "type")
            if ladder_type and shape != "unknown" and (ladder_type in LEANING_FAMILY) != (shape in LEANING_FAMILY):
                remarks.append(f"type: label or picture says {ladder_type}, the geometry says {shape} ({shape_why})")
            ladder_type = ladder_type or shape
            if ladder_type == "unknown":
                remarks.append(f"kind of ladder not determined ({shape_why}): no leaning-angle check")
            if track.full_view is False:
                remarks.append(f"no full view: every picture cuts the ladder off (the evidence photo on {track.best.cut_sides} side(s))")
            if getattr(track, "merged_from", None):
                self.merged_notes[n] = f"tracks {track.track_id} and {', '.join(str(t) for t in track.merged_from)}: one two-sided ladder seen from two sides"
            material = agree(label.material if label else None, appearance.material, "material")
            x, y = track.position
            rec = LadderRecord(
                ladder_id=(label.inventory_number if label and label.inventory_number else f"UNIDENTIFIED-{n}"),
                inventory_number=label.inventory_number if label else None,
                ladder_type=ladder_type, material=material,
                rung_count=(label.rung_count if label and label.rung_count else appearance.rung_count),
                manufacturer=label.manufacturer if label else None, article_number=label.article_number if label else None,
                length_m=label.length_m if label else None, location=location or None,
                position_map=(round(x, 2), round(y, 2)),
                first_seen=f"{min(s.stamp for s in track.sightings):.1f}", last_seen=f"{max(s.stamp for s in track.sightings):.1f}",
                photos=[f"{track.best.frame}.jpg"], has_wheels=False, has_accessories=False)
            rec.setup = appearance.setup or (SETUP_LEANING if ladder_type in LEANING_FAMILY else
                                               SETUP_STANDING if ladder_type in STANDING_FAMILY else None)
            if label is not None:
                rec.sticker = label.sticker
                if label.note:
                    remarks.append(f"label: {label.note}")
            if ladder_type in LEANING_FAMILY or ladder_type in ("multipurpose", "other") and rec.setup == SETUP_LEANING:
                rec.angle = self.fuse_angle(track)
                if rec.angle.value_deg is None and rec.angle.view:
                    remarks.append(f"leaning angle: {rec.angle.view}")
            if rec.angle.value_deg is None and ladder_type == "unknown":
                # Not judged (the kind of ladder is not known), but not thrown away either.
                measured = [(s.frame, s.measurement.angle_deg, s.measurement.sigma_deg) for s in track.sightings
                            if s.measurement is not None and s.measurement.valid and s.measurement.angle_deg is not None]
                if measured:
                    shown = ", ".join(f"{a:.1f} +- {sd:.1f} deg ({f})" for f, a, sd in measured[:6])
                    remarks.append(f"angle to the floor measured in {len(measured)} view(s), not judged: {shown}"
                                   + (" ..." if len(measured) > 6 else ""))
            rec.base_height_m, why = self.fuse_base(track)
            if rec.base_height_m is None:
                remarks.append(f"base height: {why}")
            for item in C.ITEMS:
                rec.items[item.id] = items.get(item.id) or Check()
            item_rules.normalise(rec)
            rec.reasons = remarks                    # perception notes; decide_and_write hands them to the protocol
            out.append(rec)
        return out


def decide_and_write(patrol: Patrol, today: dt.date, site: str, location: str = "", pdf: bool = True,
                     telegram: bool = False, enrich=None) -> tuple[list[LadderRecord], dict]:
    """Records of the patrol -> Java protocol (verdicts, CSV, PDFs, optional Telegram) -> records.json
    and per-ladder JSON in patrol.out. The perception's remarks go to the protocol as notes: each
    one makes the ladder at least PLEASE_CHECK.
    enrich: called with the records before the protocol decides, e.g. the visual model
    (tools/patrol_vision.py); it may fill items and add to `reasons`."""
    from . import outputs
    records = patrol.records(location or site)
    if enrich is not None:
        enrich(records)
    notes = [list(r.reasons) for r in records]
    result = outputs.write_all(records, patrol.out, today, site=site, photo_dir="photos", pdf=pdf,
                               telegram=telegram, notes=notes)
    for r, extra in zip(records, notes):              # perception notes stay visible in the records
        r.remarks.extend(n for n in extra if n not in r.remarks)
    from .record import save_records
    save_records(records, str(patrol.out / "records.json"))
    return records, result
