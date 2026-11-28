"""Stand-ins for the two parts of the pipeline that need a vision-language model: reading the
inspection label and judging the checklist items from pictures.

They do NOT look at the image. They read the simulator's ground truth and degrade it: a label
is only "read" if it is in view, large enough, not hidden and not blurred; readings and
findings are wrong with fixed probabilities. So a patrol run with these tests everything around
the model (where the robot stood, what was in view, how the decision reacts to wrong and
missing answers) and says nothing about how well a real model reads real labels.

Every probability and the size threshold below is a guess. CONFIRM with a real model on real
labels before believing any number that depends on them.
"""
from __future__ import annotations

import math

import numpy as np

from ssp import checklist as C
from ssp.interfaces import Observation
from ssp.patrol import Appearance, LabelReading
from ssp.record import DEFECT, OK, SETUP_LEANING, SETUP_STANDING, UNCERTAIN, Check, Sticker

from . import layout as L

READABLE_PX_PER_MM = 1.2      # label text counts as readable from this image scale. CONFIRM
STATE_PX_PER_MM = 0.5         # dirt or a torn label can be told from this scale. CONFIRM
P_FIELD = 0.9                 # each printed field (maker, numbers, type) is read with this probability
P_MONTH_WRONG, P_YEAR_WRONG = 0.04, 0.01
P_STATE = 0.95                # dirty / empty grid recognised as such
P_DEFECT = {"RAILS_DEFORMATION": 0.75, "RUNGS_DAMAGE": 0.9, "FEET_COMPLETE": 0.7, "SPREADER_COMPLETE": 0.9,
            "FITTINGS_DAMAGE_CORROSION": 0.6, "MARKING_INSTRUCTIONS": 0.8}
P_FALSE_DEFECT = 0.003       # per item; about one ladder in twenty gets a defect that is not there
# Items a camera can judge only roughly at patrol distance (docs/RECORD_SCHEMA.md, "weak").
WEAK_ITEMS = {"RAILS_SHARP_EDGES", "RAILS_WEAR", "RAILS_WOOD_PROTECTION", "RUNGS_SHARP_EDGES", "RUNGS_RAIL_JOINT",
              "RUNGS_WEAR", "FITTINGS_COMPLETE", "FITTINGS_WEAR", "FEET_WEAR_DAMAGE", "ACCESSORIES_COMPLETE"}
GOOD_VIEW_PIXELS = 9000       # ladder pixels in the image for a "good view"
GOOD_VIEW_RANGE = (0.9, 3.0)


def _labels_in_view(obs: Observation) -> list[dict]:
    t = obs.truth
    model, seg, fx, fy = t["model"], t["segmentation"], obs.colour_k[0], obs.colour_k[1]
    cam = t["colour_T_world"]
    out = []
    for lad in t["site"].ladders:
        if lad.sticker.missing:
            continue
        gid = model.geom(f"{lad.ladder_id}/label").id
        v, u = np.nonzero(seg == gid)
        if len(u) < 40:
            continue
        centre = t["data_geom_xpos"][gid]
        normal = t["data_geom_xmat"][gid].reshape(3, 3)[:, 2]
        to_cam = cam[:3, 3] - centre
        dist = float(np.linalg.norm(to_cam))
        cos_a = float(normal @ to_cam / dist)
        expected = fx * L.LABEL_SIZE[0] * fy * L.LABEL_SIZE[1] * max(cos_a, 0.05) / dist ** 2
        out.append({"ladder": lad, "u": float(u.mean()), "v": float(v.mean()), "area": int(len(u)),
                    "visible": min(1.0, len(u) / expected), "px_per_mm": fx * max(cos_a, 0.0) / (dist * 1000.0),
                    "distance": dist})
    return out


class MockLabelReader:
    def __init__(self, seed: int = 0, readable_px_per_mm: float = READABLE_PX_PER_MM):
        self.rng = np.random.default_rng(seed)
        self.threshold = readable_px_per_mm
        self.calls = 0

    def locate(self, obs: Observation) -> list[tuple[float, float, float]]:
        return [(c["u"], c["v"], c["area"]) for c in _labels_in_view(obs) if c["area"] >= 100]

    def read(self, obs: Observation) -> LabelReading | None:
        self.calls += 1
        h, w = obs.colour.shape[:2]
        cands = [c for c in _labels_in_view(obs) if c["area"] >= 150]
        if not cands:
            return None
        c = min(cands, key=lambda c: math.hypot(c["u"] - w / 2, c["v"] - h / 2))
        lad, st, rng = c["ladder"], c["ladder"].sticker, self.rng
        width_px = c["px_per_mm"] * L.LABEL_SIZE[0] * 1000.0
        reading = LabelReading(Sticker(found=True, readable=False), label_width_px=width_px)
        if c["visible"] < 0.5:
            reading.note = "label partly hidden"
            return reading
        if abs(obs.yaw_rate) > 0.3:
            reading.note = "frame blurred"
            return reading
        if c["px_per_mm"] >= STATE_PX_PER_MM:
            if st.torn:
                reading.sticker = Sticker(found=True, readable=False, torn=True)
                return reading
            if st.dirty and rng.random() < P_STATE:
                reading.sticker = Sticker(found=True, readable=False, dirty=True)
                return reading
        if c["px_per_mm"] < self.threshold or st.dirty:
            reading.note = f"label {width_px:.0f} px wide ({c['px_per_mm']:.2f} px/mm; {self.threshold} needed to read it)"
            return reading
        # Large and clear enough to read.
        if lad.kind:                                        # printed fields exist only on the generated labels
            pick = lambda value: value if rng.random() < P_FIELD else None
            reading.inventory_number = pick(lad.inventory_number)
            reading.manufacturer = pick(lad.manufacturer)
            reading.article_number = pick(lad.article_number)
            reading.ladder_type = pick(lad.checklist_type)
            reading.rung_count = pick(lad.rung_count)
            reading.length_m = pick(lad.length_m)
        if st.grid_empty or st.next_month is None:
            reading.sticker = (Sticker(found=True, readable=True, grid_empty=True, confidence=float(rng.uniform(0.8, 0.98)))
                               if rng.random() < P_STATE else Sticker(found=True, readable=False))
            return reading
        month, year, wrong = st.next_month, st.next_year, False
        if rng.random() < P_MONTH_WRONG:
            month, wrong = (month - 1 + int(rng.choice([-1, 1]))) % 12 + 1, True
        if rng.random() < P_YEAR_WRONG:
            year, wrong = year + int(rng.choice([-1, 1])), True
        conf = float(rng.uniform(0.6, 0.95) if wrong else rng.uniform(0.82, 0.99))
        reading.sticker = Sticker(found=True, readable=True, next_month=month, next_year=year, grid_empty=False, dirty=False,
                                  confidence=conf)
        return reading


class MockInspector:
    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed + 1000)
        self.calls = 0

    def inspect(self, views: list[tuple[Observation, tuple, str]]) -> tuple[dict[str, Check], Appearance]:
        """views: (observation, box of the ladder, photo file name)."""
        self.calls += 1
        rng = self.rng
        votes: dict[int, int] = {}
        best = (0, None, None)                                # (pixels, photo, distance)
        for obs, box, photo in views:
            t = obs.truth
            x0, y0, x1, y1 = (int(max(0, v)) for v in box)
            crop = t["ladder_of_geom"][np.clip(t["segmentation"][y0:y1, x0:x1], 0, None)] * (t["segmentation"][y0:y1, x0:x1] >= 0)
            ids, counts = np.unique(crop[crop > 0], return_counts=True)
            for i, n in zip(ids, counts):
                votes[int(i)] = votes.get(int(i), 0) + int(n)
        if not votes:
            return {}, Appearance()
        index = max(votes, key=votes.get)
        lad = views[0][0].truth["site"].ladders[index - 1]
        for obs, box, photo in views:
            t = obs.truth
            pixels = int((t["ladder_of_geom"][np.clip(t["segmentation"], 0, None)] * (t["segmentation"] >= 0) == index).sum())
            dist = math.dist(t["colour_T_world"][:2, 3], lad.footprint()[0])
            if pixels > best[0]:
                best = (pixels, photo, dist)
        good = best[0] >= GOOD_VIEW_PIXELS and GOOD_VIEW_RANGE[0] <= best[2] <= GOOD_VIEW_RANGE[1] and not lad.lying
        photo = [best[1]] if best[1] else []
        defects = {L.ANOMALY_ITEMS[a][0]: L.ANOMALY_ITEMS[a][1] for a in lad.anomalies}
        if lad.spreader_loose:
            defects["SPREADER_COMPLETE"] = L.ANOMALY_ITEMS["spreader_loose"][1]
        items: dict[str, Check] = {}
        for item in C.ITEMS:
            if item.id in C.ROBOT_CANNOT:
                continue
            if not good:
                items[item.id] = Check(UNCERTAIN, "no clear view of the whole ladder", 0.4, photo, "vlm")
            elif item.id in defects and rng.random() < P_DEFECT.get(item.id, 0.7):
                items[item.id] = Check(DEFECT, defects[item.id], float(rng.uniform(0.75, 0.97)), photo, "vlm")
            elif item.id not in defects and rng.random() < P_FALSE_DEFECT:
                items[item.id] = Check(DEFECT, "looks damaged", float(rng.uniform(0.7, 0.9)), photo, "vlm")
            elif item.id in WEAK_ITEMS:
                items[item.id] = Check(OK, "", float(rng.uniform(0.65, 0.97)), photo, "vlm")
            else:
                # A defect that was overlooked comes back as "ok" too, with a lower confidence on average.
                lo = 0.55 if item.id in defects else 0.72
                items[item.id] = Check(OK, "", float(rng.uniform(lo, 0.97)), photo, "vlm")
        app = Appearance()
        if good:
            app.ladder_type = lad.checklist_type if rng.random() < 0.9 else None
            app.material = lad.material if rng.random() < 0.9 else None
            r = rng.random()
            app.rung_count = lad.rung_count if r < 0.7 else (lad.rung_count + int(rng.choice([-1, 1])) if r < 0.9 else None)
            app.setup = SETUP_LEANING if lad.ladder_type == L.LEANING and not lad.lying else SETUP_STANDING
        return items, app
