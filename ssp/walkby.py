"""Walk past ladders -> one file per ladder -> the team's detector, checker, PDF and Telegram.

    frames -> Patrol (detection, tracking, measurement)        ssp/patrol.py
           -> per ladder track three images: the best full view, the best close-up frame, and
              the largest upright crop of the orange inspection label (ssp.label_crop)
           -> 3 s after a ladder was last seen, once:
                the team's detector on the full view            ssp.visual_model.detect_ladders (Grounding DINO, "a ladder.")
                our tag check on the full view                  ssp.tag_check: red/black block on a rail ("DO NOT USE"), free
                the team's two checkers, one paid call each     the Java label reader on the label crop (or, without a
                                                                crop, on the close-up frame), AND
                                                                ssp.visual_model.analyze_ladder on the full view
                the team's rules, PDF and Telegram              the Java protocol through ssp.outputs.write_all

Until 29 Nov only ONE of the two checkers was called per ladder: the label reader when a
close-up existed, else the visual checker. A ladder with a close-up therefore never got a
checklist finding, and the "close-up" was the sharpest frame from under 1 m, which on both
conference-room runs was a bare rail: the reader found no label, the ladder stayed
UNIDENTIFIED, and the form went out empty. Now both are called, and the reader gets the label.

Nothing of the team's code is copied or changed here; it is called. The verdict is the Java
protocol's. No ROS import: the frames come from any ssp.interfaces.SensorSource.

Costs and what leaves the laptop:
    default       dry run: no paid call, no Telegram. The PDF is written (the Java protocol is local).
    paid=True     at most two checker calls per ladder (label, full view) and CHECKER_CALLS_PER_RUN per run
    send=True     the Java protocol sends each ladder to Telegram
Every full frame that is saved, sent to OpenAI or to Telegram has people pixelated first
(ssp.privacy.PersonDetector); paid or send without an anonymiser is refused. The label crop (a
few centimetres of rail) is never pixelated. Inside the ladder's box nothing is pixelated
except the head and shoulders of a person who stands in it: a person box that overlapped the
ladder used to blur a patch of the rail.

One checker call is one call of the team's program, not one HTTP request: the label reader
asks OpenAI once to find the label and once per run to read it (2 requests with 1 run), and
repeats a failed request once.

Fails when: the robot never comes within LABEL_MAX_RANGE_M of a ladder (then there is no label
close-up, and the label is not read: millimetre text is not readable from further away); when
a ladder is passed twice more than CLOSE_AFTER_S apart (its file is closed after the first
pass if that showed it CLOSE_MIN_SIGHTINGS times; what the second pass sees is not used); and
when one ladder is two tracks that are not
merged (ssp.tracker.merge_two_sided): it is then reported twice.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import java_protocol, label_crop, outputs, tag_check
from .interfaces import Observation
from .patrol import Patrol
from .tracker import Track

FULL_VIEW_RANGE_M = (1.0, 2.5)   # the full view is taken from this far. CONFIRM
LABEL_MAX_RANGE_M = 1.0          # a label close-up is a frame from nearer than this. CONFIRM
LABEL_VIEW_HALF_DEG = 45.0       # ... with the ladder this far from straight ahead at most. CONFIRM
CLOSE_AFTER_S = 3.0              # a ladder not seen for this long is finished, once the robot is further than
                                 # LABEL_ASSIGN_MAX_M from it. CONFIRM
# ... if it was seen at least this often. A glimpse does not finish a ladder: on the bag
# ladderWithSticker the two-sided ladder is seen in 2 frames, then not for 11 s, then in 47 more;
# closed after the glimpse, it was reported from those 2 frames and the real pass was thrown
# away. A track with fewer sightings stays open until it has more, or until the run ends.
# The number is the patrol's "may not be a ladder" limit (ssp.patrol.WEAK_SIGHTINGS). CONFIRM
CLOSE_MIN_SIGHTINGS = 6
CHECKER_CALLS_PER_RUN = 16       # paid calls per run, at most two per ladder (label and full view). CONFIRM
LABEL_BEARING_TOL_DEG = 15.0     # a label seen within this angle of a ladder's direction is that ladder's. CONFIRM
LABEL_ASSIGN_MAX_M = 2.5         # ... if the ladder is no further than this (the far end of the full-view range). CONFIRM
LABEL_CROPS_KEPT = 12            # per ladder, the largest label crops are kept until the ladder is finished. CONFIRM
ORPHAN_CROPS_KEPT = 40           # label crops that no ladder could be found for yet: the ones with the most detail are kept. CONFIRM
MIN_LABEL_READ_PX = 150          # a label crop shorter than this in the frame is kept as evidence but not sent
                                 # to the reader: the smallest label of the 20 phone photos was 202 px. CONFIRM
LABEL_RUNS = 1                   # VLM runs per label read (the team's default is 3: three times the cost). CONFIRM


PERSON_IN_BOX = ("a person overlaps the ladder's box in the full view: inside the box only head and shoulders are pixelated "
                 "(ssp.privacy.HEAD_FRACTION_IN_KEPT_BOX); look at the photo before it leaves the team")


@dataclass
class Kept:
    """One image kept for a ladder."""
    frame: str
    rgb: np.ndarray
    score: float                 # what it was chosen by: larger is better
    range_m: float | None
    box: tuple | None = None     # the ladder in it, if a detection came with it
    conf: float | None = None
    sharpness: float | None = None
    label_px: tuple | None = None  # (long, short) side of the label in the frame, for a label crop


@dataclass
class LadderFile:
    """What is kept of one ladder track while the robot walks past: two images, nothing else."""
    track_id: int
    first: object = None                 # its first sighting: finds the track again after tracks were merged
    last_seen: float = -math.inf
    full: Kept | None = None             # best full view: confidence x sharpness, box whole in the image, FULL_VIEW_RANGE_M
    label: Kept | None = None            # best close-up frame: the sharpest frame from under LABEL_MAX_RANGE_M
    crops: list = field(default_factory=list)   # the largest upright crops of the orange label (ssp.label_crop), any range
    nearest_m: float | None = None       # how near the robot came at all
    closed: bool = False
    result: dict = field(default_factory=dict)

    @property
    def crop(self) -> Kept | None:
        """The crop for the reader: of the LABEL_CROPS_KEPT longest, the one with the most detail at the
        size the reader gets it. Every crop is enlarged to the same length (ssp.label_crop), so the
        variance of the Laplacian there is one number for "long in the frame" and "in focus" together:
        a short label enlarged a lot is as soft as a long one smeared by motion.
        Two earlier rules failed on the bags: "the longest" took smeared crops (all_20261128_214907), and
        "the sharpest of those within 90 % of the longest" still took a smeared 410 px crop on
        tour4_paul_model, because nothing else was within 90 % of it."""
        return max(self.crops, key=lambda k: k.sharpness or 0.0) if self.crops else None


def image_sharpness(rgb: np.ndarray) -> float:
    """Variance of the Laplacian of the grey image: larger = sharper. Noise counts as detail."""
    import cv2
    return float(cv2.Laplacian(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), cv2.CV_64F).var())


def overlap(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


class WalkBy:
    def __init__(self, patrol: Patrol, today: dt.date, site: str = "", paid: bool = False, send: bool = False,
                 label_runs: int = LABEL_RUNS, pdf: bool = True, say=print, team_detector=None, label_reader=None, visual_checker=None,
                 report_at_end: bool = False):
        """report_at_end: no ladder is finished before finish(). For a recorded tour, where nothing is gained
        by an early report: on tour3 the first ladder was seen from 2.65 m, reported when the robot turned
        away, and its label came into view from 0.5 m twenty seconds later, for a ladder already reported.
        team_detector(pil) -> [(box, score)], label_reader(photo path, out dir) -> label dict,
        visual_checker(pil) -> (inspection dict, usage): the team's three programs; given only by
        tests. By default they are ssp.visual_model.detect_ladders, the Java `label` command and
        ssp.visual_model.analyze_ladder asked with our question (ssp.site_prompt)."""
        if (paid or send) and patrol.anonymiser is None:
            raise ValueError("paid or send without an anonymiser: no image leaves the laptop with a recognisable person in it")
        self.patrol, self.today, self.site = patrol, today, site
        self.paid, self.send, self.label_runs, self.pdf, self.say = paid, send, label_runs, pdf, say
        self.out = patrol.out
        self.files: dict[int, LadderFile] = {}
        self.reported: dict[int, int] = {}       # merged track id -> ladder number
        self.ladders: list[dict] = []            # one entry per reported ladder: what step 2 asks for
        self.checker_calls = 0
        self.report_at_end = report_at_end
        self.orphans: list[tuple[Kept, tuple[float, float], float]] = []      # label crops seen where no ladder is known yet: (crop, robot x y, bearing)
        self._team_detector, self._label_reader, self._visual_checker = team_detector, label_reader, visual_checker

    # ------------------------------------------------------------------ while walking
    def observe(self, obs: Observation) -> None:
        sightings = self.patrol.observe(obs)
        owner = {id(s): t for t in self.patrol.tracker.tracks for s in t.sightings}
        in_frame: list[tuple[LadderFile, object]] = []      # (file, sighting) of this frame, for the label crops
        for s in sightings:
            track = owner.get(id(s))
            if track is None:
                continue
            f = self.files.setdefault(track.track_id, LadderFile(track.track_id, first=s))
            f.last_seen = max(f.last_seen, obs.stamp)
            if f.closed:
                continue
            in_frame.append((f, s))
            if s.range_m is not None:
                f.nearest_m = s.range_m if f.nearest_m is None else min(f.nearest_m, s.range_m)
            if (s.whole and s.sharpness and s.range_m is not None and FULL_VIEW_RANGE_M[0] <= s.range_m <= FULL_VIEW_RANGE_M[1]):
                score = s.conf * s.sharpness
                if f.full is None or score > f.full.score:
                    f.full = Kept(s.frame, obs.colour.copy(), score, s.range_m, tuple(s.box), s.conf, s.sharpness)
        near: list[tuple[float, LadderFile]] = []           # open ladders the robot stands in front of, nearest first
        if obs.pose is not None:
            sharp = None
            for f in self.files.values():
                track = self._track_of(f)
                if f.closed or track is None:
                    continue
                px, py = track.position
                d = math.hypot(px - obs.pose[0], py - obs.pose[1])
                bearing = math.degrees((math.atan2(py - obs.pose[1], px - obs.pose[0]) - obs.pose[2] + math.pi) % (2 * math.pi) - math.pi)
                f.nearest_m = d if f.nearest_m is None else min(f.nearest_m, d)
                if d < LABEL_MAX_RANGE_M and abs(bearing) <= LABEL_VIEW_HALF_DEG:
                    sharp = image_sharpness(obs.colour) if sharp is None else sharp
                    if f.label is None or sharp > f.label.score:
                        f.label = Kept(obs.name, obs.colour.copy(), sharp, d, sharpness=sharp)
                    f.last_seen = max(f.last_seen, obs.stamp)          # standing in front of it is "seeing" it
                    near.append((d, f))
        # Also when no ladder is open: a label seen before its ladder was boxed is kept without an owner.
        self._keep_label_crops(obs, in_frame, sorted(near, key=lambda n: n[0]))
        for f in [] if self.report_at_end else list(self.files.values()):
            if not f.closed and obs.stamp - f.last_seen > CLOSE_AFTER_S:
                track = self._track_of(f)
                if track is not None and len(track.sightings) >= CLOSE_MIN_SIGHTINGS:
                    # Not while the robot is still near it: the walk to the label comes after the full view.
                    # On all_20261128_214907 the HACA ladder was seen whole from 2.2 m, reported 3 s later,
                    # and its label was in view from under 1 m only 23 s after that: too late.
                    if obs.pose is not None and math.hypot(track.position[0] - obs.pose[0], track.position[1] - obs.pose[1]) <= LABEL_ASSIGN_MAX_M:
                        continue
                    self.close(f, f"not seen for {obs.stamp - f.last_seen:.1f} s")

    def _keep_label_crops(self, obs: Observation, in_frame, near) -> None:
        """The orange labels in this frame (ssp.label_crop), each given to the ladder whose box it
        lies in, or, when no box holds it, to the nearest ladder the robot stands in front of.
        Per ladder the crop with the longest label in pixels is kept: more pixels per millimetre
        of print is what the reader needs, and range alone does not say that (viewing angle).
        The LABEL_CROPS_KEPT longest are kept; which one goes to the reader: LadderFile.crop."""
        import cv2
        for c in label_crop.find_labels(cv2.cvtColor(obs.colour, cv2.COLOR_RGB2BGR)):
            cx, cy = (float(v) for v in c.corners.mean(axis=0))
            f = rng = None
            for g, s in in_frame:
                gx, gy = 0.1 * (s.box[2] - s.box[0]), 0.1 * (s.box[3] - s.box[1])
                if s.box[0] - gx <= cx <= s.box[2] + gx and s.box[1] - gy <= cy <= s.box[3] + gy:
                    f, rng = g, s.range_m
                    break
            if f is None and near:
                rng, f = near[0]
            if f is None:
                f, rng = self._ladder_in_direction(obs, cx)
            if f is None and obs.pose is not None and c.long_px >= MIN_LABEL_READ_PX:
                # Nobody to give it to yet: the robot may be looking at the label of a ladder it has not boxed so
                # far (on tour3 the labels of 350 to 381 px came before the ladder's track existed). Kept with the
                # direction it was seen in; the ladder that turns out to stand there gets it when it is finished.
                rgb = cv2.cvtColor(c.image, cv2.COLOR_BGR2RGB)
                fx, _, cx0, _ = obs.colour_k
                self.orphans.append((Kept(obs.name, rgb, c.long_px, None, sharpness=image_sharpness(rgb), label_px=(round(c.long_px), round(c.short_px))),
                                     (obs.pose[0], obs.pose[1]), obs.pose[2] - math.atan2(cx - cx0, fx)))
                self.orphans.sort(key=lambda o: -(o[0].sharpness or 0.0))
                del self.orphans[ORPHAN_CROPS_KEPT:]
                continue
            if f is not None and c.long_px >= MIN_LABEL_READ_PX:
                # An inspection label on it: this is a ladder, whatever its shape says (a ladder standing folded
                # and upright is "vertical and narrow" like a column and was dropped for that).
                known = getattr(self.patrol.tracker, "known_ladders", None)
                if known is not None:
                    known.add(f.track_id)
            if f is not None and (len(f.crops) < LABEL_CROPS_KEPT or c.long_px > min(k.score for k in f.crops)):
                rgb = cv2.cvtColor(c.image, cv2.COLOR_BGR2RGB)
                f.crops.append(Kept(obs.name, rgb, c.long_px, rng, sharpness=image_sharpness(rgb),      # at the reader's size
                                    label_px=(round(c.long_px), round(c.short_px))))
                f.crops.sort(key=lambda k: -k.score)
                del f.crops[LABEL_CROPS_KEPT:]

    def _ladder_in_direction(self, obs: Observation, label_x: float):
        """(file, distance) of the open ladder that stands where the label is seen, or (None, None).

        Standing in front of a label the detector has no box (the ladder fills the picture) and the
        ladder's position is usually more than LABEL_MAX_RANGE_M from the robot's reference point, so
        the two rules above give the crop to nobody: on the bag all_20261128_214907 the largest crops
        (200 to 283 px) were lost that way. Here the direction decides: the label's column in the image
        gives its bearing from the camera; a ladder whose position lies within LABEL_BEARING_TOL_DEG of
        that bearing and no further than LABEL_ASSIGN_MAX_M is the one; the nearest if there are several.
        Fails when: two ladders stand behind each other in that direction (the nearer one gets the crop)."""
        if obs.pose is None:
            return None, None
        fx, _, cx0, _ = obs.colour_k
        bearing = obs.pose[2] - math.atan2(label_x - cx0, fx)          # image x grows to the right = turning clockwise
        best = None
        for f in self.files.values():
            track = self._track_of(f)
            if f.closed or track is None:
                continue
            px, py = track.position
            d = math.hypot(px - obs.pose[0], py - obs.pose[1])
            off = abs((math.atan2(py - obs.pose[1], px - obs.pose[0]) - bearing + math.pi) % (2 * math.pi) - math.pi)
            if d <= LABEL_ASSIGN_MAX_M and math.degrees(off) <= LABEL_BEARING_TOL_DEG and (best is None or d < best[0]):
                best = (d, f)
        if best is None:
            return None, None
        best[1].last_seen = max(best[1].last_seen, obs.stamp)              # looking at its label is "seeing" it
        return best[1], best[0]

    def finish(self) -> list[dict]:
        for f in list(self.files.values()):
            if not f.closed:
                self.close(f, "end of the run")
        # Which box in which frame belongs to which reported ladder: for drawing them (tools/demo_video.py).
        tracks = []
        for t in self.patrol.tracks():
            number = next((self.reported[i] for i in [t.track_id, *getattr(t, "merged_from", [])] if i in self.reported), None)
            if number is not None and number <= len(self.ladders):
                entry = self.ladders[number - 1]
                tracks.append({"number": number, "ladder_id": entry.get("ladder_id"), "verdict": entry.get("verdict"),
                               "position_map": [round(float(v), 3) for v in t.position],
                               "sightings": [[s.frame, *(round(float(v), 1) for v in s.box)] for s in t.sightings]})
        (self.out / "tracks.json").write_text(json.dumps(tracks), encoding="utf-8")
        (self.out / "walkby.json").write_text(json.dumps({"paid": self.paid, "send": self.send, "checker_calls": self.checker_calls,
                                                          "checker_calls_allowed": CHECKER_CALLS_PER_RUN if self.paid else 0,
                                                          "ladders": self.ladders}, indent=1, ensure_ascii=False), encoding="utf-8")
        return self.ladders

    def _track_of(self, f: LadderFile) -> Track | None:
        """The tracker's track this file belongs to now (tracks are merged as the walk goes on)."""
        for t in self.patrol.tracker.tracks:
            if t.track_id == f.track_id or any(s is f.first for s in t.sightings):
                return t
        return None

    # ------------------------------------------------------------------ when a ladder is finished
    def close(self, f: LadderFile, why: str) -> None:
        f.closed = True
        merged = self.patrol.tracks()
        index = next((i for i, t in enumerate(merged) if any(s is f.first for s in t.sightings)), None)
        if index is None:
            raw = self._track_of(f)
            f.result = {"record": False, "why": f"seen {len(raw.sightings) if raw else 0} time(s): not a ladder record"}
            self.say(f"track {f.track_id} closed ({why}): {f.result['why']}", flush=True)
            return
        track = merged[index]
        # Reported already, under its own number or under that of a track it has been merged with since
        # (found on the replay of all_20261128_214907: tracks 1 and 2 were merged, and the ladder was still
        # reported twice, because the first report was filed under track 2 and the merged track is number 1).
        ids = [track.track_id, *getattr(track, "merged_from", [])] + [g.track_id for g in self.files.values()
                                                                      if any(s is g.first for s in track.sightings)]
        earlier = next((self.reported[i] for i in ids if i in self.reported), None)
        if earlier is not None:
            self.reported[track.track_id] = earlier
            f.result = {"record": False, "why": f"the same ladder as number {earlier}, already reported"}
            self.say(f"track {f.track_id} closed ({why}): {f.result['why']}", flush=True)
            return
        number = len(self.ladders) + 1
        self.reported[track.track_id] = number
        for g in self.files.values():                       # ... and under the number of every track that is part of it
            if any(s is g.first for s in track.sightings):
                self.reported[g.track_id] = number
        # The two images of every track that is part of this ladder: the best of each kind.
        parts = [g for g in self.files.values() if g is f or any(s is g.first for s in track.sightings)]
        full = max((g.full for g in parts if g.full is not None), key=lambda k: k.score, default=None)
        label = max((g.label for g in parts if g.label is not None), key=lambda k: k.score, default=None)
        # Label crops kept without an owner whose line of sight passes this ladder (same rule as _ladder_in_direction).
        px, py = track.position
        mine, rest = [], []
        for kept, (rx, ry), bearing in self.orphans:
            d = math.hypot(px - rx, py - ry)
            off = abs((math.atan2(py - ry, px - rx) - bearing + math.pi) % (2 * math.pi) - math.pi)
            if d <= LABEL_ASSIGN_MAX_M and math.degrees(off) <= LABEL_BEARING_TOL_DEG:
                kept.range_m = d
                mine.append(kept)
            else:
                rest.append((kept, (rx, ry), bearing))
        self.orphans = rest
        crop = max([g.crop for g in parts if g.crop is not None] + mine, key=lambda k: k.sharpness or 0.0, default=None)
        nearest = min((g.nearest_m for g in parts if g.nearest_m is not None), default=None)
        for g in parts:
            g.closed = True
        record = self.patrol.records(self.site)[index]
        folder = self.out / f"ladder_{number:02d}"
        photos = folder / "photos"
        photos.mkdir(parents=True, exist_ok=True)
        entry = {"number": number, "tracks": sorted({g.track_id for g in parts}), "closed": why, "sightings": len(track.sightings),
                 "nearest_m": None if nearest is None else round(nearest, 2), "type": record.ladder_type, "folder": str(folder)}
        if mine:
            entry["label_crops_seen_before_the_ladder_was_boxed"] = len(mine)       # given to it by direction (self.orphans)
        # For planning the next recording: was the ladder ever whole in the picture from the distance a full view wants?
        ranges = sorted(round(s.range_m, 2) for s in track.sightings if s.whole and s.range_m is not None and 1.5 <= s.range_m <= 2.5)
        entry["whole_views_from_1.5_to_2.5_m"] = {"count": len(ranges), "ranges_m": ranges[:1] + ranges[-1:] if ranges else []}
        notes = list(record.reasons)

        # 1. The two images, people pixelated, saved. Nothing else of this ladder is kept.
        full_name = label_name = labelcrop_name = None
        box = None
        extra_items: list[dict] = []          # observations of ours for the Java rules, beside the record's
        if full is not None:
            full_name, box = f"{full.frame}_full.jpg", full.box
            self._save(full.rgb, photos / full_name, keep=[full.box])
            if getattr(self.patrol.anonymiser, "last_person_in_kept_box", False):
                entry["person_inside_ladder_box"] = PERSON_IN_BOX
            entry["full_view"] = {"photo": full_name, "range_m": round(full.range_m, 2), "detector_confidence": round(full.conf, 2),
                                  "sharpness": round(full.sharpness, 1)}
        else:
            best = track.best                                   # no whole view from 1 to 2.5 m: the patrol's evidence photo instead
            source = self.patrol.photo_dir / f"{best.frame}.jpg"
            if source.is_file():
                full_name, box = f"{best.frame}_full.jpg", best.box
                shutil.copyfile(source, photos / full_name)     # saved by the patrol: pixelated already
                if source.name in getattr(self.patrol, "photos_person_in_ladder_box", ()):
                    entry["person_inside_ladder_box"] = PERSON_IN_BOX
            entry["full_view"] = {"photo": full_name, "range_m": None if best.range_m is None else round(best.range_m, 2),
                                  "note": f"no whole view from {FULL_VIEW_RANGE_M[0]} to {FULL_VIEW_RANGE_M[1]} m: the patrol's evidence photo"}
            notes.append(f"no whole view of the ladder from {FULL_VIEW_RANGE_M[0]} to {FULL_VIEW_RANGE_M[1]} m")
        if label is not None:
            label_name = f"{label.frame}_label.jpg"
            self._save(label.rgb, photos / label_name)
            entry["label_close_up"] = {"photo": label_name, "range_m": round(label.range_m, 2), "sharpness": round(label.sharpness, 1)}
        else:
            entry["label_close_up"] = None
        if crop is not None:
            import cv2
            labelcrop_name = f"{crop.frame}_labelcrop.jpg"      # a few centimetres of rail: never pixelated
            cv2.imwrite(str(photos / labelcrop_name), cv2.cvtColor(crop.rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 95])
            entry["label_crop"] = {"photo": labelcrop_name, "range_m": None if crop.range_m is None else round(crop.range_m, 2),
                                   "label_px_in_frame": list(crop.label_px), "sharpness": round(crop.sharpness or 0.0, 1),
                                   "sent_to_reader": crop.label_px[0] >= MIN_LABEL_READ_PX}
            if crop.label_px[0] < MIN_LABEL_READ_PX:
                notes.append(f"inspection label seen only {crop.label_px[0]} px long (under {MIN_LABEL_READ_PX} px): not read")
        else:
            entry["label_crop"] = None
        if label is None and crop is None:
            notes.append(f"no label close-up: the robot never came nearer than {LABEL_MAX_RANGE_M} m"
                         + (f" (nearest {nearest:.2f} m)" if nearest is not None else "") + ", and no orange label was found in any frame: the label was not read")
        elif crop is None:
            notes.append("no orange inspection label found in any frame of this ladder")

        # 2. The team's detector on the full view; its box gives the crop the checker looks at.
        crop_name = None
        if full_name is not None:
            crop_name, entry["team_detector"] = self._team_crop(photos / full_name, box)
            # 2b. Our tag check: the DO NOT USE block on a rail. A hit is a DEFECT on a hard row (Z4, or Z1
            #     with a jar that has no Z4: java_protocol.tag_item_id): by the team's rule the ladder is NOT_OK.
            entry["do_not_use_block"] = self._tag_check(photos / full_name, box, extra_items, None if full is None else full.rgb)
            if entry["do_not_use_block"].get("not_counted_on_a_person"):
                notes.append("a block of the DO NOT USE tag's colours lies on a person in the full view: not counted as a tag, look at the photo")
        # 3. The team's two checkers: one paid call each, or what the calls would be.
        read_crop = labelcrop_name if crop is not None and crop.label_px[0] >= MIN_LABEL_READ_PX else None
        label_extra: dict = {}
        entry["checker"] = self._check(record, photos, read_crop or label_name, bool(read_crop), crop_name, entry, notes, label_extra)
        tag = (entry["checker"].get("visual_checker") or {}).get("out_of_use_tag")
        if tag and tag["finding"] == "DEFECT":
            if extra_items:               # colour check and model agree: the model's words go onto the form as well
                extra_items[0]["remark"] += f' Bildmodell: "{tag["remark"][:80]}"'
            else:
                # Only the model sees a tag. Measured on 8 photos (29 Nov): it called the orange Layher sleeve of
                # the wooden ladder an out-of-use tag. Alone it is therefore a doubt (PLEASE_CHECK), not a defect.
                notes.append(f"the visual checker reports an out-of-use tag (\"{tag['remark'][:80]}\") where the colour check "
                             "found no block: not counted as a defect, look at the ladder")
        # 4. The team's rules, PDF and Telegram.
        record.photos = [n for n in (full_name, labelcrop_name or label_name) if n]
        try:
            result = outputs.write_all([record], folder, self.today, site=self.site, photo_dir="photos", pdf=self.pdf,
                                       telegram=self.send, notes=[notes], label_extras=[label_extra or None],
                                       extra_items=[extra_items or None])
            pdfs = sorted(str(p) for p in Path(result["pdf_dir"]).glob("*.pdf")) if self.pdf else []
            entry.update(verdict=record.verdict, ladder_id=record.ladder_id, pdf=pdfs[0] if pdfs else None, protocol_errors=result["errors"])
            # The Java rules name the form themselves. An id that was read but comes from a label reading
            # under their 0.80 is not used by them (tour4_paul_model, 29 Nov: course box "L3" read, reading
            # confidence 0.75, form UNIDENTIFIED-1). Said here so that the two names can be matched.
            try:
                form_id = json.loads((folder / "results.json").read_text(encoding="utf-8"))["ladders"][0]["ladder_id"]
            except (OSError, ValueError, KeyError, IndexError):
                form_id = None
            if form_id and form_id != record.ladder_id:
                entry["form_id"] = form_id
                entry["id_note"] = (f"id {record.ladder_id} was read, but the form is named {form_id}: the Java rules do not use an id "
                                    "from a label reading they do not call safely read")
            entry["telegram"] = ("not sent (no --send)" if not self.send else
                                 "ok" if result["exit"] == 0 and not any("elegram" in e for e in result["errors"]) else
                                 f"FAILED (exit {result['exit']}): " + "; ".join(e for e in result["errors"] if "elegram" in e)[:300])
        except java_protocol.JavaProtocolError as e:
            entry.update(verdict=None, pdf=None, telegram="not sent: the protocol did not run", protocol_errors=[str(e)])
        f.result = entry
        self.ladders.append(entry)
        (folder / "walkby.json").write_text(json.dumps(entry, indent=1, ensure_ascii=False), encoding="utf-8")
        self.say("ladder: " + json.dumps(entry, ensure_ascii=False), flush=True)

    def _tag_check(self, photo: Path, box, extra_items: list[dict], rgb: np.ndarray | None = None) -> dict:
        """The DO NOT USE block in the full view: inside the ladder's box and on a rail (ssp.tag_check).
        rgb: the same view before pixelation, when there is one (the person detector sees more on it).

        A block that lies on a person is not counted: on the bag all_20261128_214907 3 of 1209 ladder boxes
        had a "block" on the dark red pullover of a person standing in the ladder's box, in front of a
        rail. The person detector's box held all three (tools/tag_check_bags.py). It is said in the
        entry, so the ladder stays PLEASE_CHECK for it instead of becoming NOT_OK."""
        import cv2
        image = cv2.imread(str(photo))
        blocks = tag_check.find_blocks(image, box)
        on_person: list = []
        detector = self.patrol.anonymiser
        if blocks and detector is not None and hasattr(detector, "boxes"):
            people = detector.boxes(rgb if rgb is not None else cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
            centre = lambda t: ((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2)  # noqa: E731
            on_person = [t for t in blocks if any(p[0] <= centre(t)[0] <= p[2] and p[1] <= centre(t)[1] <= p[3] for p in people)]
            blocks = [t for t in blocks if t not in on_person]
        out = {"found": bool(blocks), "how": "ssp.tag_check: a block of the tag's colours inside the ladder's box and on a rail "
                                             "(red clip, black plate with bright lettering); the words are not read",
               "blocks": [{"box": list(t.box), "area_px": t.area_px, "face": t.face, "rail_angle_deg": t.rail_angle_deg} for t in blocks[:5]]}
        if on_person:
            out["not_counted_on_a_person"] = [list(t.box) for t in on_person]
        if blocks:
            name = photo.name.replace("_full.jpg", "_tag.jpg")
            # Evidence: the block and its surroundings, turned so that the rail lies flat and the words read left to right.
            cv2.imwrite(str(photo.with_name(name)), tag_check.upright(image, blocks[0]), [cv2.IMWRITE_JPEG_QUALITY, 95])
            out["photo"], out["row"] = name, java_protocol.tag_item_id()
            extra_items.append(tag_check.java_item(blocks, name, item_id=out["row"]))
            self.say("  " + tag_check.note_for(blocks), flush=True)
        return out

    def _save(self, rgb: np.ndarray, path: Path, keep: list | None = None) -> None:
        """keep: boxes left sharp (the ladder), see ssp.privacy.blur_regions."""
        import cv2
        if self.patrol.anonymiser is not None:
            rgb, seen = self.patrol.anonymiser.anonymise(rgb, keep=keep) if keep else self.patrol.anonymiser.anonymise(rgb)
            self.patrol.photos_with_people += int(seen)
        cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])

    def _team_crop(self, photo: Path, our_box) -> tuple[str | None, dict]:
        """The team's Grounding DINO on the (pixelated) full view. Of its boxes the one that
        overlaps ours most is the ladder; the crop is cut the team's way (8 % padding)."""
        from PIL import Image

        from . import visual_model
        with Image.open(photo) as im:
            image = im.convert("RGB")
        try:
            found = (self._team_detector or visual_model.detect_ladders)(image)
        except Exception as e:                                # their model could not be loaded or run: say so, go on with our box
            found, problem = [], f"{type(e).__name__}: {e}"
        else:
            problem = ""
        info = {"model": visual_model.MODEL_ID, "prompt": "a ladder.", "boxes": len(found)}
        best = max(found, key=lambda bs: overlap(bs[0], our_box) if our_box else bs[1], default=None)
        if best is not None and (our_box is None or overlap(best[0], our_box) > 0.0):
            box, info["confidence"], info["overlap_with_our_box"] = best[0], round(float(best[1]), 2), round(overlap(best[0], our_box), 2) if our_box else None
        elif our_box is not None:
            box, info["note"] = our_box, (problem or "found no box on our ladder") + ": the crop is cut from our box"
        else:
            return None, {**info, "note": problem or "no box at all: no crop"}
        crop = visual_model.crop_ladder(image, box)
        name = photo.name.replace("_full.jpg", "_crop.jpg")
        crop.save(photo.with_name(name), quality=92)
        return name, info

    def _check(self, record, photos: Path, label_name: str | None, is_crop: bool, crop_name: str | None, entry: dict,
               notes: list[str], label_extra: dict) -> dict:
        """Both of the team's checkers for this ladder, if paid and within the cap: the label
        reader on the label image, the visual checker on the full view. Each is one paid call.
        label_extra is filled with the reader's "label" block, for the fields the record cannot carry."""
        out = {"called": False, "calls": 0, "label_reader": None, "visual_checker": None}
        plan = [("label_reader", "label reader (Java, OpenAI)", label_name), ("visual_checker", "visual checker (ssp.visual_model.analyze_ladder, OpenAI)", crop_name)]
        out["which"] = " + ".join(which for _, which, image in plan if image) or None
        if out["which"] is None:
            notes.append("no image for the checkers")
            return {**out, "why": "no image"}
        for key, which, image in plan:
            part = {"which": which, "image": image, "called": False}
            out[key] = part
            if image is None:
                part["why"] = "no image"
                notes.append("no label image: the label was not read" if key == "label_reader" else "no full view: the checklist was not judged")
                continue
            if not self.paid:
                part["why"] = "dry run (no --paid): this is the call that would be made"
                continue
            if self.checker_calls >= CHECKER_CALLS_PER_RUN:
                part["why"] = f"cap of {CHECKER_CALLS_PER_RUN} calls per run reached"
                notes.append(f"{which} was not asked: {CHECKER_CALLS_PER_RUN} paid calls per run are allowed")
                continue
            self.checker_calls += 1
            part["called"] = True
            try:
                if key == "label_reader":
                    label = dict((self._label_reader or self._java_label)(photos / image, photos.parent / "label_read", locate=not is_crop))
                    # The protocol's ladder id is the box "L3" on the course label; the reader's id is the
                    # serial or internal number. The box is taken from the reader's transcription if it is there.
                    box_id = java_protocol.course_id(label.pop("_label_text", None))
                    label_extra.update({k: v for k, v in label.items() if v is not None})
                    reading = java_protocol.label_json_to_reading(label, image)
                    record.sticker = reading.sticker
                    record.sticker.evidence = [image]
                    if box_id or reading.inventory_number:
                        record.inventory_number = record.ladder_id = box_id or reading.inventory_number
                    for name in ("manufacturer", "article_number", "material", "rung_count", "length_m"):
                        if getattr(reading, name) is not None:
                            setattr(record, name, getattr(reading, name))
                    if reading.ladder_type and record.ladder_type == "unknown":
                        record.ladder_type = reading.ladder_type
                    part["label"] = {"id": reading.inventory_number, "course_id": box_id, "year": reading.sticker.next_year, "month": reading.sticker.next_month,
                                     "readable": reading.sticker.readable, "found": reading.sticker.found,
                                     "fields": sorted(k for k, v in label.items() if v is not None and k != "photo"),
                                     "range_m": (entry.get("label_crop") if is_crop else entry.get("label_close_up") or {}).get("range_m")}
                else:
                    from PIL import Image

                    from tools.enrich_ladder import fill_record

                    from . import site_prompt
                    from .items import normalise
                    with Image.open(photos / image) as im:      # our question (ssp/site_prompt.py), the team's model call
                        result, usage = (self._visual_checker or site_prompt.analyze_ladder_site)(im.convert("RGB"))
                    part["prompt"] = site_prompt.VERSION
                    fill_record(record, result, image)
                    normalise(record)
                    part["usage"] = usage
                    part["items_answered"] = len(result.get("items", []))
                    finding, conf, remark = site_prompt.out_of_use_tag(result)
                    if finding is not None:
                        part["out_of_use_tag"] = {"finding": finding, "confidence": conf, "remark": remark}
            except Exception as e:                            # their program failed: a note, never a silent gap
                part["error"] = f"{type(e).__name__}: {e}"[:400]
                notes.append(f"{which} failed: {part['error'][:200]}")
        out["calls"] = sum(1 for key, _, _ in plan if out[key] and out[key]["called"])
        out["called"] = out["calls"] > 0
        if not self.paid:
            out["why"] = "dry run (no --paid): these are the calls that would be made"
            notes.append("dry run: the checkers were not asked")
        return out

    def _java_label(self, photo: Path, out_dir: Path, locate: bool = True) -> dict:
        """The team's label reader: `java -jar ladder-protocol.jar label` on one photo. Paid.
        locate=False for our upright label crop: its own locate request would be paid for nothing."""
        import os
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = ["java", "-jar", str(java_protocol.find_jar()), "label", "--photos", str(photo), "--output", str(out_dir),
               "--runs", str(self.label_runs), "--max-photos", "1", "--learned", str(out_dir / "learned_ladders.json")]
        if not locate:
            cmd.append("--no-locate")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=os.environ.copy())
        (out_dir / "label_java.log").write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
        files = sorted(p for p in out_dir.glob("*.json") if p.name != "learned_ladders.json")
        if not files:
            raise RuntimeError(f"the label command wrote no result (exit {proc.returncode}), see {out_dir / 'label_java.log'}")
        doc = json.loads(files[0].read_text(encoding="utf-8"))
        return {**doc.get("label", {}), "_label_text": doc.get("label_reading", {}).get("label_text")}
