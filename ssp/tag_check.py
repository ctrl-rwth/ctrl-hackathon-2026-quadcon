"""The "DO NOT USE" block on a ladder rail: found by colour and shape. No model, no paid call.

The course marks a ladder that is out of use with a box clipped around a rail. One face is
black with the white words DO NOT USE and a red rim; the other faces are plain red. The team's
detector is asked for "a ladder." only and says nothing about it; this check looks for the
block inside the ladder's box, from either side.

How it is found (numbers measured on Oguz's 73 phone photos of 29 Nov, data/do_not_use):

red face     1. Red pixels: hue within RED_HUE of 0 (the hue circle wraps), saturated, not dark.
                Measured on the block: hue 0..5 from zero, saturation 166..255, value 143..217.
                The orange labels (hue 11..14), wood (15..18), the red-brown floor tiles (9..10)
                and the orange first-aid box (7..10) are outside.
             2. Connected red regions; kept if block-shaped: filled, not a thin line, and at
                least MIN_AREA_FRAC of the ladder's box.
black face   3. Very dark pixels (value under BLACK_VAL_MAX; the block's black measured 6..14,
                the dark carpet 55..69). Connected dark regions of block shape are kept only if
                they carry both marks of the tag: red on their rim (the red sides of the box
                show as a thin border) and bright pixels inside (the white words).

What it cannot do: read the words. From the red side there are no words at all. A hit is a
block of the tag's colours on the ladder, which on this course means the tag.

Fails when: something else red and block-shaped is inside the ladder's box (a red sign on the
wall behind the rungs, a fire extinguisher, a red tool on a step): false alarm, and the ladder
is reported NOT OK. The block is seen edge-on, is in deep shadow, or is smaller than
MIN_SIDE_PX in the image (far away): missed. The ladder's box is cut by the image border where
the block is: missed. So a hit only ever makes the verdict stricter, and no hit is not a
clearance. What a hit does to the verdict is decided in ssp/walkby.py and the Java rules.

Hit and false-alarm counts on the photos: PROGRESS.md, item 4. Not measured on the robot's
camera when this was written. CONFIRM every number there.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

RED_HUE = 6                 # OpenCV hue units either side of 0. Block: 0..5; floor tiles and orange: 7 and more
RED_SAT_MIN = 140           # block: 166..255
RED_VAL_MIN = 80            # block: 143..217. CONFIRM in shadow
BLACK_VAL_MAX = 45          # block's black face: 6..14 (39 with reflections); dark carpet: 55..69. CONFIRM on the robot camera
WHITE_VAL_MIN = 150         # the words on the black face. CONFIRM
WHITE_SAT_MAX = 90          # CONFIRM
MIN_AREA_FRAC = 0.0008      # block area / ladder box area. CONFIRM
MIN_SIDE_PX = 8             # shorter side of the block in the image. CONFIRM
MAX_ASPECT = 4.0            # longer side / shorter side: the block is a short box, not a strip. CONFIRM
FILL_MIN = 0.6              # region area / its rotated rectangle. CONFIRM
RIM_RED_MIN = 0.03          # black face: red fraction of the ring around the dark region (measured 0.07..0.09 incl. inside). CONFIRM
WORDS_MIN, WORDS_MAX = 0.01, 0.35   # black face: bright fraction inside the dark region's rectangle (measured 0.04..0.05). CONFIRM
MAX_AREA_FRAC = 0.25        # a "block" larger than this share of the ladder's box is background (a red wall, a black door). CONFIRM

# What a hit becomes in the protocol (decided by Oguz on 29 Nov: a ladder with the block is not
# usable, directly). The team's rules have no input "blocked by a tag", and their code is not
# edited. The hit is therefore reported as a DEFECT on row Z1 (RAILS_NO_PATCH, "Keine Flickung
# oder Bandage am Holm", DGUV Information 208-016): the one hard row that is about a foreign
# object fixed around a rail. A DEFECT there with confidence >= 0.8 is NOT_OK ("Leiter sofort
# aussondern") by the team's own rule, and the remark below is printed on the form, so the reader
# sees what was actually found. CONFIRM the row with Paul and Mara; a row of its own would be cleaner.
TAG_ITEM_ID = "RAILS_NO_PATCH"
# Measured on the 73 photos (whole image, judged by eye on thumbnails): 47 photos were flagged and
# all 47 show the block; none of the 20 photos without a block was flagged; 6 of 53 with a block
# were missed. Zero false alarms in 20 photos bounds the false-alarm rate at about 15 % (rule of
# three, 95 %). 0.9 is our reading of that, not a model's number. Phone photos, the same rooms
# as the course: NOT measured on the robot's camera. CONFIRM
TAG_CONFIDENCE = 0.9


@dataclass
class TagBlock:
    box: tuple[int, int, int, int]      # x0, y0, x1, y1 in the image
    area_px: int
    face: str                           # "red" | "black"
    black_next_to_it: bool              # red face: a black strip touches it (the block seen across its edge)
    detail: str = ""

    def describe(self) -> str:
        what = "black block with a red rim and bright lettering" if self.face == "black" else (
            "red block with black next to it" if self.black_next_to_it else "red block")
        return f"{what}, {self.box[2] - self.box[0]} x {self.box[3] - self.box[1]} px"


def _regions(mask: np.ndarray, box_area: float):
    """Block-shaped connected regions of a mask: (label image, [(index, area, x, y, w, h)])."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < MIN_AREA_FRAC * box_area or area > MAX_AREA_FRAC * box_area:
            continue
        (_, _), (rw, rh), _ = cv2.minAreaRect(cv2.findNonZero((lab == i).astype(np.uint8)))
        short, long_ = min(rw, rh), max(rw, rh)
        if short < MIN_SIDE_PX or long_ / short > MAX_ASPECT or area / (rw * rh) < FILL_MIN:
            continue
        out.append((i, area, *(int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))))
    return lab, out


def find_blocks(bgr: np.ndarray, ladder_box=None) -> list[TagBlock]:
    """Tag blocks inside ladder_box (x0, y0, x1, y1; None = whole image), largest first."""
    h, w = bgr.shape[:2]
    x0, y0, x1, y1 = (0, 0, w, h) if ladder_box is None else (
        max(0, int(ladder_box[0])), max(0, int(ladder_box[1])), min(w, int(ladder_box[2])), min(h, int(ladder_box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    H, W = hsv.shape[:2]
    box_area = float(H * W)
    k = np.ones((max(3, round(0.004 * max(H, W)) | 1),) * 2, np.uint8)
    red = (cv2.inRange(hsv, (0, RED_SAT_MIN, RED_VAL_MIN), (RED_HUE, 255, 255))
           | cv2.inRange(hsv, (180 - RED_HUE, RED_SAT_MIN, RED_VAL_MIN), (179, 255, 255)))
    red_closed = cv2.morphologyEx(red, cv2.MORPH_CLOSE, k)
    black = (hsv[..., 2] < BLACK_VAL_MAX).astype(np.uint8) * 255
    white = ((hsv[..., 2] > WHITE_VAL_MIN) & (hsv[..., 1] < WHITE_SAT_MAX))
    found: list[TagBlock] = []

    # Red face.
    _, regions = _regions(red_closed, box_area)
    for _, area, bx, by, bw, bh in regions:
        gx, gy = max(2, bw // 2), max(2, bh // 2)
        strips = [black[max(0, by - gy): by, bx: bx + bw], black[by + bh: min(H, by + bh + gy), bx: bx + bw],
                  black[by: by + bh, max(0, bx - gx): bx], black[by: by + bh, bx + bw: min(W, bx + bw + gx)]]
        frac = max((float((st > 0).mean()) for st in strips if st.size), default=0.0)
        found.append(TagBlock((x0 + bx, y0 + by, x0 + bx + bw, y0 + by + bh), area, "red", frac >= 0.5, f"black strip {frac:.2f}"))

    # Black face: a dark block with a red rim and bright lettering. The lettering is closed over first.
    dark_closed = cv2.morphologyEx(black, cv2.MORPH_CLOSE, np.ones((k.shape[0] * 2 + 1,) * 2, np.uint8))
    _, regions = _regions(dark_closed, box_area)
    for _, area, bx, by, bw, bh in regions:
        g = max(2, round(0.2 * min(bw, bh)))
        a, b, c, d = max(0, bx - g), max(0, by - g), min(W, bx + bw + g), min(H, by + bh + g)
        ring = np.ones((d - b, c - a), bool)
        ring[by - b + g: by - b + bh - g, bx - a + g: bx - a + bw - g] = False      # the ring straddles the edge, g inside and g outside
        rim_red = float((red[b:d, a:c] > 0)[ring].mean()) if ring.any() else 0.0
        words = float(white[by: by + bh, bx: bx + bw].mean())
        if rim_red >= RIM_RED_MIN and WORDS_MIN <= words <= WORDS_MAX:
            box = (x0 + bx, y0 + by, x0 + bx + bw, y0 + by + bh)
            # The red rim of this block is also a "red region" of its own in some views: one block, not two.
            found = [t for t in found if not (t.face == "red" and _overlap(t.box, _grow(box, g)) > 0.5)]
            found.append(TagBlock(box, area, "black", True, f"red rim {rim_red:.2f}, bright inside {words:.2f}"))
    found.sort(key=lambda t: -t.area_px)
    return found


def _grow(box, g):
    return (box[0] - g, box[1] - g, box[2] + g, box[3] + g)


def _overlap(small, big) -> float:
    """Share of `small` that lies inside `big`."""
    w = min(small[2], big[2]) - max(small[0], big[0])
    h = min(small[3], big[3]) - max(small[1], big[1])
    area = (small[2] - small[0]) * (small[3] - small[1])
    return 0.0 if w <= 0 or h <= 0 or area <= 0 else w * h / area


def note_for(blocks: list[TagBlock]) -> str | None:
    """The sentence for the run's log, or None when nothing was found."""
    if not blocks:
        return None
    first = next((t for t in blocks if t.face == "black"), blocks[0])
    return (f"'DO NOT USE' block: {first.describe()} ({len(blocks)} block(s) of the tag's colours in the ladder's box); "
            "found by colour and shape, the words were not read")


def java_item(blocks: list[TagBlock], photo: str | None, words: str | None = None, confidence: float = TAG_CONFIDENCE) -> dict | None:
    """The observation for the Java protocol when the block was found (see TAG_ITEM_ID), or None.
    words: what a reader made of the lettering, if anything read it. The remark is German
    because it is printed on the German form."""
    if not blocks and not words:
        return None
    if blocks:
        first = next((t for t in blocks if t.face == "black"), blocks[0])
        seen = "schwarzer Block mit rotem Rand und heller Schrift" if first.face == "black" else "roter Block"
        how = f"per Farbe und Form erkannt ({seen} am Holm)"
    else:
        how = "vom Bildmodell erkannt"
    read = f'; gelesene Schrift: "{words.strip()[:60]}"' if words and words.strip() else "; Schrift nicht gelesen"
    return {"id": TAG_ITEM_ID, "finding": "DEFECT", "confidence": confidence,
            "remark": f"Sperrkennzeichnung DO NOT USE am Holm: Leiter ist gesperrt, nicht verwenden ({how}{read})",
            "photo": photo}
