"""Walk past ladders -> one file per ladder -> the team's detector, checker, PDF and Telegram.

    frames -> Patrol (detection, tracking, measurement)        ssp/patrol.py
           -> per ladder track two images: the best full view and the best label close-up
           -> 3 s after a ladder was last seen, once:
                the team's detector on the full view            ssp.visual_model.detect_ladders (Grounding DINO, "a ladder.")
                the team's checker, ONE paid call               the Java label reader on the close-up if there is one,
                                                                otherwise ssp.visual_model.analyze_ladder on the full view
                the team's rules, PDF and Telegram              the Java protocol through ssp.outputs.write_all

Nothing of the team's code is copied or changed here; it is called. The verdict is the Java
protocol's. No ROS import: the frames come from any ssp.interfaces.SensorSource.

Costs and what leaves the laptop:
    default       dry run: no paid call, no Telegram. The PDF is written (the Java protocol is local).
    paid=True     at most one checker call per ladder and CHECKER_CALLS_PER_RUN per run
    send=True     the Java protocol sends each ladder to Telegram
Every image that is saved, sent to OpenAI or to Telegram has people pixelated first
(ssp.privacy.PersonDetector); paid or send without an anonymiser is refused.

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

from . import java_protocol, outputs
from .interfaces import Observation
from .patrol import Patrol
from .tracker import Track

FULL_VIEW_RANGE_M = (1.0, 2.5)   # the full view is taken from this far. CONFIRM
LABEL_MAX_RANGE_M = 1.0          # a label close-up is a frame from nearer than this. CONFIRM
LABEL_VIEW_HALF_DEG = 45.0       # ... with the ladder this far from straight ahead at most. CONFIRM
CLOSE_AFTER_S = 3.0              # a ladder not seen for this long is finished. CONFIRM
# ... if it was seen at least this often. A glimpse does not finish a ladder: on the bag
# ladderWithSticker the two-sided ladder is seen in 2 frames, then not for 11 s, then in 47 more;
# closed after the glimpse, it was reported from those 2 frames and the real pass was thrown
# away. A track with fewer sightings stays open until it has more, or until the run ends.
# The number is the patrol's "may not be a ladder" limit (ssp.patrol.WEAK_SIGHTINGS). CONFIRM
CLOSE_MIN_SIGHTINGS = 6
CHECKER_CALLS_PER_RUN = 8        # paid calls per run, at most one per ladder. CONFIRM
LABEL_RUNS = 1                   # VLM runs per label read (the team's default is 3: three times the cost). CONFIRM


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


@dataclass
class LadderFile:
    """What is kept of one ladder track while the robot walks past: two images, nothing else."""
    track_id: int
    first: object = None                 # its first sighting: finds the track again after tracks were merged
    last_seen: float = -math.inf
    full: Kept | None = None             # best full view: confidence x sharpness, box whole in the image, FULL_VIEW_RANGE_M
    label: Kept | None = None            # best label close-up: the sharpest frame from under LABEL_MAX_RANGE_M
    nearest_m: float | None = None       # how near the robot came at all
    closed: bool = False
    result: dict = field(default_factory=dict)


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
                 label_runs: int = LABEL_RUNS, pdf: bool = True, say=print, team_detector=None, label_reader=None, visual_checker=None):
        """team_detector(pil) -> [(box, score)], label_reader(photo path, out dir) -> label dict,
        visual_checker(pil) -> (inspection dict, usage): the team's three programs; given only by
        tests. By default they are ssp.visual_model.detect_ladders, the Java `label` command and
        ssp.visual_model.analyze_ladder."""
        if (paid or send) and patrol.anonymiser is None:
            raise ValueError("paid or send without an anonymiser: no image leaves the laptop with a recognisable person in it")
        self.patrol, self.today, self.site = patrol, today, site
        self.paid, self.send, self.label_runs, self.pdf, self.say = paid, send, label_runs, pdf, say
        self.out = patrol.out
        self.files: dict[int, LadderFile] = {}
        self.reported: dict[int, int] = {}       # merged track id -> ladder number
        self.ladders: list[dict] = []            # one entry per reported ladder: what step 2 asks for
        self.checker_calls = 0
        self._team_detector, self._label_reader, self._visual_checker = team_detector, label_reader, visual_checker

    # ------------------------------------------------------------------ while walking
    def observe(self, obs: Observation) -> None:
        sightings = self.patrol.observe(obs)
        owner = {id(s): t for t in self.patrol.tracker.tracks for s in t.sightings}
        for s in sightings:
            track = owner.get(id(s))
            if track is None:
                continue
            f = self.files.setdefault(track.track_id, LadderFile(track.track_id, first=s))
            f.last_seen = max(f.last_seen, obs.stamp)
            if f.closed:
                continue
            if s.range_m is not None:
                f.nearest_m = s.range_m if f.nearest_m is None else min(f.nearest_m, s.range_m)
            if (s.whole and s.sharpness and s.range_m is not None and FULL_VIEW_RANGE_M[0] <= s.range_m <= FULL_VIEW_RANGE_M[1]):
                score = s.conf * s.sharpness
                if f.full is None or score > f.full.score:
                    f.full = Kept(s.frame, obs.colour.copy(), score, s.range_m, tuple(s.box), s.conf, s.sharpness)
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
        for f in list(self.files.values()):
            if not f.closed and obs.stamp - f.last_seen > CLOSE_AFTER_S:
                track = self._track_of(f)
                if track is not None and len(track.sightings) >= CLOSE_MIN_SIGHTINGS:
                    self.close(f, f"not seen for {obs.stamp - f.last_seen:.1f} s")

    def finish(self) -> list[dict]:
        for f in list(self.files.values()):
            if not f.closed:
                self.close(f, "end of the run")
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
        if track.track_id in self.reported:
            f.result = {"record": False, "why": f"the same ladder as number {self.reported[track.track_id]}, already reported"}
            self.say(f"track {f.track_id} closed ({why}): {f.result['why']}", flush=True)
            return
        number = len(self.ladders) + 1
        self.reported[track.track_id] = number
        # The two images of every track that is part of this ladder: the best of each kind.
        parts = [g for g in self.files.values() if g is f or any(s is g.first for s in track.sightings)]
        full = max((g.full for g in parts if g.full is not None), key=lambda k: k.score, default=None)
        label = max((g.label for g in parts if g.label is not None), key=lambda k: k.score, default=None)
        nearest = min((g.nearest_m for g in parts if g.nearest_m is not None), default=None)
        for g in parts:
            g.closed = True
        record = self.patrol.records(self.site)[index]
        folder = self.out / f"ladder_{number:02d}"
        photos = folder / "photos"
        photos.mkdir(parents=True, exist_ok=True)
        entry = {"number": number, "tracks": sorted({g.track_id for g in parts}), "closed": why, "sightings": len(track.sightings),
                 "nearest_m": None if nearest is None else round(nearest, 2), "type": record.ladder_type, "folder": str(folder)}
        notes = list(record.reasons)

        # 1. The two images, people pixelated, saved. Nothing else of this ladder is kept.
        full_name = label_name = None
        box = None
        if full is not None:
            full_name, box = f"{full.frame}_full.jpg", full.box
            self._save(full.rgb, photos / full_name)
            entry["full_view"] = {"photo": full_name, "range_m": round(full.range_m, 2), "detector_confidence": round(full.conf, 2),
                                  "sharpness": round(full.sharpness, 1)}
        else:
            best = track.best                                   # no whole view from 1 to 2.5 m: the patrol's evidence photo instead
            source = self.patrol.photo_dir / f"{best.frame}.jpg"
            if source.is_file():
                full_name, box = f"{best.frame}_full.jpg", best.box
                shutil.copyfile(source, photos / full_name)     # saved by the patrol: pixelated already
            entry["full_view"] = {"photo": full_name, "range_m": None if best.range_m is None else round(best.range_m, 2),
                                  "note": f"no whole view from {FULL_VIEW_RANGE_M[0]} to {FULL_VIEW_RANGE_M[1]} m: the patrol's evidence photo"}
            notes.append(f"no whole view of the ladder from {FULL_VIEW_RANGE_M[0]} to {FULL_VIEW_RANGE_M[1]} m")
        if label is not None:
            label_name = f"{label.frame}_label.jpg"
            self._save(label.rgb, photos / label_name)
            entry["label_close_up"] = {"photo": label_name, "range_m": round(label.range_m, 2), "sharpness": round(label.sharpness, 1)}
        else:
            entry["label_close_up"] = None
            notes.append(f"no label close-up: the robot never came nearer than {LABEL_MAX_RANGE_M} m"
                         + (f" (nearest {nearest:.2f} m)" if nearest is not None else "") + ": the label was not read")

        # 2. The team's detector on the full view; its box gives the crop the checker looks at.
        crop_name = None
        if full_name is not None:
            crop_name, entry["team_detector"] = self._team_crop(photos / full_name, box)
        # 3. The team's checker: one paid call, or what it would be.
        entry["checker"] = self._check(record, photos, label_name, crop_name, entry, notes)
        # 4. The team's rules, PDF and Telegram.
        record.photos = [n for n in (full_name, label_name) if n]
        try:
            result = outputs.write_all([record], folder, self.today, site=self.site, photo_dir="photos", pdf=self.pdf,
                                       telegram=self.send, notes=[notes])
            pdfs = sorted(str(p) for p in Path(result["pdf_dir"]).glob("*.pdf")) if self.pdf else []
            entry.update(verdict=record.verdict, ladder_id=record.ladder_id, pdf=pdfs[0] if pdfs else None, protocol_errors=result["errors"])
            entry["telegram"] = ("not sent (no --send)" if not self.send else
                                 "ok" if result["exit"] == 0 and not any("elegram" in e for e in result["errors"]) else
                                 f"FAILED (exit {result['exit']}): " + "; ".join(e for e in result["errors"] if "elegram" in e)[:300])
        except java_protocol.JavaProtocolError as e:
            entry.update(verdict=None, pdf=None, telegram="not sent: the protocol did not run", protocol_errors=[str(e)])
        f.result = entry
        self.ladders.append(entry)
        (folder / "walkby.json").write_text(json.dumps(entry, indent=1, ensure_ascii=False), encoding="utf-8")
        self.say("ladder: " + json.dumps(entry, ensure_ascii=False), flush=True)

    def _save(self, rgb: np.ndarray, path: Path) -> None:
        import cv2
        if self.patrol.anonymiser is not None:
            rgb, seen = self.patrol.anonymiser.anonymise(rgb)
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

    def _check(self, record, photos: Path, label_name: str | None, crop_name: str | None, entry: dict, notes: list[str]) -> dict:
        """One call of the team's checker for this ladder, if paid and within the cap."""
        which = "label reader (Java, OpenAI)" if label_name else "visual checker (ssp.visual_model.analyze_ladder, OpenAI)" if crop_name else None
        image = label_name or crop_name
        out = {"which": which, "image": image, "called": False}
        if which is None:
            notes.append("no image for the checker")
            return {**out, "why": "no image"}
        if not self.paid:
            notes.append("dry run: the checker was not asked")
            return {**out, "why": "dry run (no --paid): this is the call that would be made"}
        if self.checker_calls >= CHECKER_CALLS_PER_RUN:
            notes.append(f"the checker was not asked: {CHECKER_CALLS_PER_RUN} paid calls per run are allowed")
            return {**out, "why": f"cap of {CHECKER_CALLS_PER_RUN} calls per run reached"}
        self.checker_calls += 1
        out["called"] = True
        try:
            if label_name:
                label = (self._label_reader or self._java_label)(photos / label_name, photos.parent / "label_read")
                reading = java_protocol.label_json_to_reading(label, label_name)
                record.sticker = reading.sticker
                record.sticker.evidence = [label_name]
                if reading.inventory_number:
                    record.inventory_number = record.ladder_id = reading.inventory_number
                for name in ("manufacturer", "article_number", "material", "rung_count", "length_m"):
                    if getattr(reading, name) is not None:
                        setattr(record, name, getattr(reading, name))
                if reading.ladder_type and record.ladder_type == "unknown":
                    record.ladder_type = reading.ladder_type
                out["label"] = {"id": reading.inventory_number, "year": reading.sticker.next_year, "month": reading.sticker.next_month,
                                "readable": reading.sticker.readable, "found": reading.sticker.found,
                                "range_m": entry["label_close_up"]["range_m"]}
            else:
                from PIL import Image

                from tools.enrich_ladder import fill_record

                from . import visual_model
                from .items import normalise
                with Image.open(photos / crop_name) as im:
                    result, usage = (self._visual_checker or visual_model.analyze_ladder)(im.convert("RGB"))
                fill_record(record, result, crop_name)
                normalise(record)
                out["usage"] = usage
                out["items_answered"] = len(result.get("items", []))
        except Exception as e:                                # their program failed: a note, never a silent gap
            out["error"] = f"{type(e).__name__}: {e}"[:400]
            notes.append(f"the checker failed: {out['error'][:200]}")
        return out

    def _java_label(self, photo: Path, out_dir: Path) -> dict:
        """The team's label reader: `java -jar ladder-protocol.jar label` on one photo. Paid."""
        import os
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = ["java", "-jar", str(java_protocol.find_jar()), "label", "--photos", str(photo), "--output", str(out_dir),
               "--runs", str(self.label_runs), "--max-photos", "1", "--learned", str(out_dir / "learned_ladders.json")]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=os.environ.copy())
        (out_dir / "label_java.log").write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
        files = sorted(p for p in out_dir.glob("*.json") if p.name != "learned_ladders.json")
        if not files:
            raise RuntimeError(f"the label command wrote no result (exit {proc.returncode}), see {out_dir / 'label_java.log'}")
        return json.loads(files[0].read_text(encoding="utf-8")).get("label", {})
