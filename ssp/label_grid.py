"""The month of the next inspection from the label's month grid, by position. No model, no reading of digits.

The course label has one grid "Nächste regelmäßige Leiternprüfung": 2 rows of 6 boxes in a
fixed order, 01..06 above 07..12. The inspector marks one box (a cross, a stroke, a punch).
Which month it is follows from WHERE the mark is, not from the two small digits printed in
the box, and a position survives blur that digits do not.

Input: the upright label crop of ssp/label_crop.py. Steps:

1. Size. The crop is brought to a fixed width (WORK_WIDTH) so that all lengths below are in
   the same units whatever the camera distance was.
2. Ink. Pixels clearly darker than their surroundings (adaptive threshold): print, box lines,
   pen strokes.
3. The grid. It is twelve separate boxes, 2 x 6, with small gaps. The drawn outlines of such
   an arrangement are slid over the ink at every plausible box size. At each place: the share
   of the outlines that is inked, minus the inked share of the narrow bands just inside the
   outlines (print leaves them free; a black bar or a block of text does not). The best place
   is the grid if its outlines are inked to GRID_FIT_MIN and at least DIGIT_BOXES_MIN of the
   twelve boxes hold print (their two digits). (Two earlier tries failed and are
   gone: three long horizontal lines, because the boxes do not share lines; and plain cross-
   correlation of the outlines, which preferred an empty patch with one line through it.)
4. The cells. Per cell, the middle of the box (the lines are left out): the share of pen-
   coloured pixels (blue to violet, the colour of a ball pen on the orange label). A box is
   marked if that share reaches PEN_FRAC_MIN. Ink is not used: every box has two printed
   digits, so ink alone marks nothing.
5. Answer: the month(s) of the marked boxes from their position; "empty" if none is marked;
   and a confidence = how well the grid was found x how clearly the marked box stands out
   from the next one (or, for "empty", how far the strongest box stays under the limit).

Fails when: the grid is hidden, cut off or curled (not found: None, never a guess); the
label is so small that the boxes are a few pixels (not found, or found with low confidence);
a pen stroke crosses two boxes (two months: ambiguous, no single month); the mark is made
with a BLACK pen or is a punched hole (no pen colour: missed, reads "empty"). The confidence
is a made-up scale, not a probability: with four photos of one marked label it cannot be
calibrated. A caller must treat "empty" from a small crop with care. CONFIRM every number.

The year is not in the grid. sticker_year() below reads the large number on the round sticker
by comparing its four digits with drawn digits; it needs digits about 12 px high or more.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

WORK_WIDTH = 360            # px the crop is resized to; a box is then 23..34 px on the photo crops. CONFIRM
BOX_MIN, BOX_MAX = 0.055, 0.11   # box side / crop width that is looked for (measured on the photo crops: 0.065..0.095). CONFIRM
GAP_FRAC = 0.10             # gap between two boxes / box side (the boxes are separate squares). CONFIRM
SEARCH_ROWS = (0.30, 0.90)  # the grid is looked for in this part of the crop's height. CONFIRM
GRID_FIT_MIN = 0.55         # share of the twelve box outlines that must be inked. CONFIRM
GRID_SCORE_MIN = 0.35       # ... and that share minus the inked share of the bands inside the outlines. CONFIRM
DIGIT_INK = (0.15, 0.75)    # every box holds two printed digits: inked share of a box's middle (measured 0.24..0.69). CONFIRM
DIGIT_BOXES_MIN = 10        # ... in at least this many of the twelve boxes, or the place is not the grid. CONFIRM
PEN_HUE = (90, 175)         # OpenCV hue of ball-pen blue to violet (the label's orange is 8..16). CONFIRM
PEN_SAT_MIN = 25            # CONFIRM
# Share of a box's middle that is pen-coloured for "marked". Measured on five located grids of the
# phone photos: 0.00 in all 58 unmarked boxes, 0.14 and 0.28 in the two marked ones (p04, p07). CONFIRM
PEN_FRAC_MIN = 0.05


@dataclass
class GridReading:
    found: bool                                   # the grid was located
    months: list[int] = field(default_factory=list)   # marked months, 1..12; empty list with found=True: grid empty
    confidence: float = 0.0
    grid_fit: float = 0.0                         # share of the grid's 10 lines that is inked, 0..1
    box_px: float = 0.0                           # height of one box in the crop as given (before resizing)
    cell_scores: list[float] = field(default_factory=list)   # 12 values, >= 1.0 means marked
    box: tuple | None = None                      # x0, y0, x1, y1 of the grid in the crop as given
    why: str = ""

    @property
    def month(self) -> int | None:
        return self.months[0] if self.found and len(self.months) == 1 else None

    @property
    def empty(self) -> bool | None:
        return (not self.months) if self.found else None


def _ink(bgr: np.ndarray) -> np.ndarray:
    grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    block = max(15, (bgr.shape[1] // 8) | 1)
    return cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 12) > 0


def _template(side: int) -> tuple[np.ndarray, np.ndarray, int]:
    """(outlines of 2 x 6 separate boxes of this side, the band just inside every outline that
    print leaves free, the pitch from one box to the next)."""
    pitch = side + max(1, round(GAP_FRAC * side))
    lines = np.zeros((pitch + side, 5 * pitch + side), np.float32)
    free = np.zeros_like(lines)
    w = max(1, round(0.06 * side))
    lo, hi = max(w + 1, round(0.09 * side)), max(w + 2, round(0.17 * side))
    for r in range(2):
        for c in range(6):
            x, y = c * pitch, r * pitch
            cv2.rectangle(lines, (x, y), (x + side - 1, y + side - 1), 1.0, w)
            cv2.rectangle(free, (x + lo, y + lo), (x + side - 1 - lo, y + side - 1 - lo), 1.0, max(1, hi - lo))
    return lines, free, pitch


def _find_grid(ink: np.ndarray) -> tuple[float, tuple[int, int, int, int]] | None:
    """(fit, (x0, y0, side, pitch)) of the best 2 x 6 arrangement of boxes in an ink mask, or None.

    For every box size from BOX_MIN to BOX_MAX of the width and every place: the share of the
    twelve outlines that is inked, minus the share of the bands just inside the outlines that
    is inked. The second term is what tells a row of boxes from a black bar or a block of
    text, which ink the outlines just as well. Then the place is corrected by whole boxes, and
    fit is the outlined share of its second-worst box."""
    H, W = ink.shape
    thick = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)   # tolerance of 1 px for the outlines
    thin = ink.astype(np.float32)
    top, bottom = int(SEARCH_ROWS[0] * H), int(SEARCH_ROWS[1] * H)
    best = None
    for side in range(max(8, int(BOX_MIN * W)), int(BOX_MAX * W) + 1):
        lines, free, pitch = _template(side)
        if lines.shape[1] >= W or lines.shape[0] >= bottom - top:
            continue
        on = cv2.matchTemplate(thick[top:bottom], lines, cv2.TM_CCORR) / float(lines.sum())
        off = cv2.matchTemplate(thin[top:bottom], free, cv2.TM_CCORR) / float(free.sum())
        _, score, _, (x, y) = cv2.minMaxLoc(on - off)
        if best is None or score > best[0]:
            best = (float(score), float(on[y, x]), (int(x), int(y) + top, side, pitch))
    if best is None or best[0] < GRID_SCORE_MIN:
        return None if best is None else (0.0, best[2])
    # The best place can be one or two boxes off sideways: ten of twelve outlines still fit there.
    # Among the places shifted by whole boxes, take the one whose WORST box is outlined best.
    _, _, (x0, y0, side, pitch) = best

    def worst_box(x: int, y: int) -> float:
        w = max(1, round(0.06 * side))
        vals = []
        for r in range(2):
            for c in range(6):
                bx, by = x + c * pitch, y + r * pitch
                if bx < 0 or by < 0 or bx + side > W or by + side > H:
                    return 0.0
                box = thick[by: by + side, bx: bx + side]
                edge = np.concatenate([box[:w].ravel(), box[-w:].ravel(), box[:, :w].ravel(), box[:, -w:].ravel()])
                vals.append(float(edge.mean()))
        return sorted(vals)[1]                 # the second worst: one box may be hidden or torn

    shifts = [(worst_box(x0 + dx * pitch, y0 + dy * pitch), -abs(dx) - abs(dy), x0 + dx * pitch, y0 + dy * pitch)
              for dx in (-2, -1, 0, 1, 2) for dy in (-1, 0, 1)]
    fit, _, x0, y0 = max(shifts)
    return fit, (x0, y0, side, pitch)


def read_grid(crop_bgr: np.ndarray) -> GridReading:
    """The month grid of an upright label crop. found=False: no grid was located (nothing is guessed)."""
    if crop_bgr is None or crop_bgr.size == 0:
        return GridReading(False, why="no image")
    scale = WORK_WIDTH / crop_bgr.shape[1]
    img = cv2.resize(crop_bgr, (WORK_WIDTH, max(2, int(round(crop_bgr.shape[0] * scale)))),
                     interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    ink = _ink(img)
    best = _find_grid(ink)
    if best is None or best[0] < GRID_FIT_MIN:
        return GridReading(False, grid_fit=round(best[0], 2) if best else 0.0,
                           why="the crop is too small for twelve boxes" if best is None
                           else f"best place for twelve boxes has only {best[0]:.2f} of their outlines inked")
    fit, (x0, y0, side, pitch) = best
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    pen = (hsv[..., 0] >= PEN_HUE[0]) & (hsv[..., 0] <= PEN_HUE[1]) & (hsv[..., 1] >= PEN_SAT_MIN)
    pen_frac, ink_frac = [], []
    m = max(1, round(0.2 * side))                                # leave the box lines out
    for r in range(2):
        for c in range(6):
            a, t = x0 + c * pitch + m, y0 + r * pitch + m
            cell_pen, cell_ink = pen[t: t + side - 2 * m, a: a + side - 2 * m], ink[t: t + side - 2 * m, a: a + side - 2 * m]
            pen_frac.append(float(cell_pen.mean()) if cell_pen.size else 0.0)
            ink_frac.append(float(cell_ink.mean()) if cell_ink.size else 0.0)
    printed = sum(DIGIT_INK[0] <= v <= DIGIT_INK[1] for v in ink_frac)
    if printed < DIGIT_BOXES_MIN:
        return GridReading(False, grid_fit=round(fit, 2), why=f"only {printed} of 12 boxes hold print: not the month grid")
    # Pen colour only. Ink was tried as a second cue ("clearly more ink than the other boxes") and
    # dropped: every box holds two printed digits, and on a 263 px label it called box 06 marked.
    scores = [round(p / PEN_FRAC_MIN, 2) for p in pen_frac]
    marked = [i + 1 for i, v in enumerate(scores) if v >= 1.0]
    ordered = sorted(scores, reverse=True)
    if len(marked) == 1:
        clear = (ordered[0] - max(ordered[1], 0.0)) / ordered[0]
    elif not marked:
        clear = 1.0 - max(ordered[0], 0.0)
    else:
        clear = 0.0                                              # several boxes marked: no single month
    return GridReading(True, marked, round(max(0.0, min(1.0, fit * clear)), 2), round(fit, 2), round(side / scale, 1),
                       scores, (round(x0 / scale), round(y0 / scale), round((x0 + 5 * pitch + side) / scale), round((y0 + pitch + side) / scale)),
                       why=f"{len(marked)} of 12 boxes marked")


# ---------------------------------------------------------------------------- the year on the round sticker

STICKER_HUES = ((100, 135), (140, 178))     # OpenCV hue of the blue and of the pink/magenta sticker. CONFIRM
DIGIT_MIN_PX = 10                           # digits lower than this in the crop are not compared. CONFIRM
DIGIT_MATCH_MIN = 0.55                      # overlap (intersection over union) with the drawn digit. CONFIRM
DIGIT_MARGIN_MIN = 0.06                     # ... and this much better than the second best digit. CONFIRM
_DIGITS: dict[str, np.ndarray] = {}


def _drawn_digits() -> dict[str, np.ndarray]:
    """The digits 0..9 in a bold sans face (DejaVu Sans Bold), each as a 16 x 24 mask."""
    if not _DIGITS:
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 60)
        for ch in "0123456789":
            im = Image.new("L", (80, 90), 0)
            ImageDraw.Draw(im).text((10, 5), ch, fill=255, font=font)
            a = np.asarray(im) > 128
            ys, xs = np.nonzero(a)
            _DIGITS[ch] = cv2.resize(a[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1].astype(np.uint8), (16, 24),
                                     interpolation=cv2.INTER_AREA) > 0
    return _DIGITS


def sticker_year(crop_bgr: np.ndarray) -> tuple[int | None, float, str]:
    """(year, confidence, why) from the large number on the round inspection sticker of an upright label crop.

    The sticker is the largest blue or pink blob in the upper part of the label. In its upper
    half the bright shapes of about equal height that stand in a row are the digits of the
    year; each is scaled to 16 x 24 and compared with drawn digits (overlap). All four must
    match, the number must be 20xx, and each match must beat the second best digit by a margin;
    otherwise None. The confidence is the weakest of the four overlaps.
    Fails when: the digits are lower than DIGIT_MIN_PX (far away), the sticker is turned (the
    Layher factory sticker is often upside down: nothing is read), or the face of the digits
    differs much from the drawn one. Only tested on the phone photos. CONFIRM"""
    if crop_bgr is None or crop_bgr.size == 0:
        return None, 0.0, "no image"
    H, W = crop_bgr.shape[:2]
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    disc = np.zeros((H, W), np.uint8)
    for lo, hi in STICKER_HUES:
        disc |= cv2.inRange(hsv, (lo, 70, 60), (hi, 255, 255))
    disc[int(0.6 * H):] = 0
    disc = cv2.morphologyEx(disc, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(disc, connectivity=8)
    if n < 2:
        return None, 0.0, "no blue or pink sticker found"
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    if w < 0.15 * W or h < 0.5 * w:
        return None, 0.0, "the coloured blob is too small or too flat to be the sticker"
    top = hsv[y: y + h // 2, x: x + w]
    bright = ((top[..., 2] > 170) & (top[..., 1] < 90)).astype(np.uint8)
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(bright, connectivity=8)
    glyphs = [tuple(int(st2[j, k]) for k in range(5)) for j in range(1, n2)
              if st2[j, cv2.CC_STAT_HEIGHT] >= DIGIT_MIN_PX and 0.25 <= st2[j, cv2.CC_STAT_WIDTH] / st2[j, cv2.CC_STAT_HEIGHT] <= 1.0]
    if len(glyphs) < 4:
        return None, 0.0, f"{len(glyphs)} digit-sized bright shapes in the upper half of the sticker (4 needed, {DIGIT_MIN_PX} px high or more)"
    # The four of most similar height that stand in one row.
    glyphs.sort(key=lambda g: -g[3])
    row = None
    for a in range(len(glyphs) - 3):
        four = glyphs[a: a + 4]
        if four[3][3] >= 0.8 * four[0][3] and max(g[1] for g in four) - min(g[1] for g in four) <= 0.4 * four[0][3]:
            row = sorted(four)
            break
    if row is None:
        return None, 0.0, "no four bright shapes of equal height in a row"
    drawn = _drawn_digits()
    text, weakest = "", 1.0
    for gx, gy, gw, gh, _ in row:
        g = cv2.resize((lab2[gy: gy + gh, gx: gx + gw] > 0).astype(np.uint8), (16, 24), interpolation=cv2.INTER_AREA) > 0
        scores = sorted(((float((g & d).sum()) / max(1.0, float((g | d).sum())), ch) for ch, d in drawn.items()), reverse=True)
        if scores[0][0] < DIGIT_MATCH_MIN or scores[0][0] - scores[1][0] < DIGIT_MARGIN_MIN:
            return None, 0.0, f"a digit is not clear enough (best {scores[0][1]} {scores[0][0]:.2f}, next {scores[1][1]} {scores[1][0]:.2f})"
        text += scores[0][1]
        weakest = min(weakest, scores[0][0])
    if not text.startswith("20"):
        return None, 0.0, f"read {text}: not a year 20xx"
    return int(text), round(weakest, 2), f"digits {row[0][3]} px high"
