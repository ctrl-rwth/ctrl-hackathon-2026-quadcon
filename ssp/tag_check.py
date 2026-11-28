"""A "DO NOT USE" tag on a ladder rail: found by colour and shape. No model, no paid call.

The team's detector is asked for "a ladder." only; it says nothing about a tag that a person
put on the ladder to take it out of use. This check looks, inside the ladder's box, for what
the course ladder carries: a red block on a rail, with or without a black block next to it.

How it is found:
1. Red: hue within RED_HUE of 0 (the hue circle wraps, so 0..RED_HUE and 180-RED_HUE..179),
   saturated and not dark. Orange labels (hue 11..14) and wood (15..18) are outside.
2. Connected red regions inside the ladder box; kept if they are at least MIN_AREA_FRAC of the
   box and reasonably filled (a block, not scattered pixels of a red cable or a reflection).
3. Black next to it: the four strips that touch the block (above, below, left, right; half
   the block deep). If one of them is at least BLACK_NEAR_FRAC black, the block is "red and black".

What it cannot do: read the words. Red and black next to each other on a rail is taken as a
possible tag, never as proof; the text "DO NOT USE" has to be read by a person or by the paid
reader. A red tool, a red ladder part (hinge cap, foot) or a red wall seen between the rungs
gives a false alarm; a tag seen edge-on or in shadow is missed. Because of both, a hit only
ever makes the verdict stricter (a note for the protocol), and no hit is not a clearance.

Every number is a guess (no photo of the tagged ladder was available on 29 Nov). CONFIRM
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

RED_HUE = 6                 # OpenCV hue units either side of 0. CONFIRM
RED_SAT_MIN = 140           # CONFIRM
RED_VAL_MIN = 80            # CONFIRM
BLACK_VAL_MAX = 60          # CONFIRM
MIN_AREA_FRAC = 0.0015      # red region area / ladder box area. CONFIRM
MIN_SIDE_PX = 8             # CONFIRM
FILL_MIN = 0.6              # region area / its rotated rectangle. CONFIRM
BLACK_NEAR_FRAC = 0.5       # black fraction of the blackest of the four strips touching the red block. CONFIRM


@dataclass
class TagBlock:
    box: tuple[int, int, int, int]      # x0, y0, x1, y1 in the image
    area_px: int
    black_next_to_it: bool
    black_fraction: float

    def describe(self) -> str:
        kind = "red and black block" if self.black_next_to_it else "red block"
        return f"{kind} on the ladder, {self.box[2] - self.box[0]} x {self.box[3] - self.box[1]} px"


def find_blocks(bgr: np.ndarray, ladder_box=None) -> list[TagBlock]:
    """Red blocks inside ladder_box (x0, y0, x1, y1; None = whole image), largest first."""
    h, w = bgr.shape[:2]
    x0, y0, x1, y1 = (0, 0, w, h) if ladder_box is None else (
        max(0, int(ladder_box[0])), max(0, int(ladder_box[1])), min(w, int(ladder_box[2])), min(h, int(ladder_box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    red = (cv2.inRange(hsv, (0, RED_SAT_MIN, RED_VAL_MIN), (RED_HUE, 255, 255))
           | cv2.inRange(hsv, (180 - RED_HUE, RED_SAT_MIN, RED_VAL_MIN), (179, 255, 255)))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    black = hsv[..., 2] < BLACK_VAL_MAX
    n, lab, stats, _ = cv2.connectedComponentsWithStats(red, connectivity=8)
    box_area = (x1 - x0) * (y1 - y0)
    found = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < MIN_AREA_FRAC * box_area:
            continue
        (_, _), (rw, rh), _ = cv2.minAreaRect(cv2.findNonZero((lab == i).astype(np.uint8)))
        if min(rw, rh) < MIN_SIDE_PX or area / (rw * rh) < FILL_MIN:
            continue
        bx, by, bw, bh = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        # Black next to it: the four strips that touch the block, each as wide as the block's side
        # and half the block deep. One strip that is mostly black is enough (the tag's black half).
        gx, gy = max(2, bw // 2), max(2, bh // 2)
        H, W = black.shape
        strips = [black[max(0, by - gy): by, bx: bx + bw], black[by + bh: min(H, by + bh + gy), bx: bx + bw],
                  black[by: by + bh, max(0, bx - gx): bx], black[by: by + bh, bx + bw: min(W, bx + bw + gx)]]
        frac = max((float(st.mean()) for st in strips if st.size), default=0.0)
        found.append(TagBlock((x0 + bx, y0 + by, x0 + bx + bw, y0 + by + bh), area, frac >= BLACK_NEAR_FRAC, round(frac, 2)))
    found.sort(key=lambda t: -t.area_px)
    return found


def note_for(blocks: list[TagBlock]) -> str | None:
    """The sentence for the protocol's perception notes, or None when nothing was found."""
    if not blocks:
        return None
    both = [t for t in blocks if t.black_next_to_it]
    first = (both or blocks)[0]
    return (f"possible 'DO NOT USE' tag: {first.describe()} ({len(blocks)} red block(s) in the ladder's box); "
            "the words were not read. If the tag says DO NOT USE the ladder is out of use: do not use it until a person has checked")
