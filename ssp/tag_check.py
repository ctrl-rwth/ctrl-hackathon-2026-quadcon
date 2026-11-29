"""The "DO NOT USE" block on a ladder rail: found by colour and shape. No model, no paid call.

The course marks a ladder that is out of use with a red clip around a rail that carries a
black plate with the white words DO NOT USE. From the plate's side it is a black block with a
red rim; from behind it is a plain red block; from an angle it is a black and a red
parallelogram side by side. The team's detector is asked for "a ladder." only and says
nothing about it; this check looks for the block inside the ladder's box and on a rail.

How it is found (numbers measured on Oguz's 73 phone photos of 29 Nov, data/do_not_use):

1. Colour. Red: hue within RED_HUE of 0 (the hue circle wraps), saturated, not dark; measured
   on the block: hue 0..5 from zero, saturation 166..255, value 143..217. The orange labels
   (hue 11..14), wood (15..18), the red-brown floor tiles (9..10) and the orange first-aid box
   (7..10) are outside. Black: value under BLACK_VAL_MAX (the plate measured 6..14, the dark
   carpet 55..69).
2. One block. Every red region is a seed; the largest black region that touches it is the
   plate beside the clip. The plate counts if it is compact: at least SOLIDITY_MIN of its
   convex hull (a parallelogram passes, a ragged patch does not), not a thin strip, not tiny,
   not most of the ladder's box, and with bright lettering inside. Plate and seed are one block.
3. Otherwise the red region alone is tested the same way (the clip seen from behind).
4. Inside the ladder's box: only the box is searched (a red cabinet on the wall beside the
   ladder is not looked at).
5. On a rail: straight edges must run through the block and continue beyond it at both ends
   (the rail goes on above and below the clip). A red or black thing that merely lies inside the ladder's box, seen between the rungs, has
   no such edges and is dropped.
6. A plain red side has no lettering: red with bright letters on it (the maker's red sticker
   on a rail) is not the clip.

What it cannot do: read the words. From behind there are no words at all. A hit is a block of
the tag's colours clipped on a rail, which on this course means the tag.

Fails when: something else red, plain and compact sits on a rail (a red clamp, tape), or is
seen through the ladder exactly where a rail or bar crosses it (d36: a person in a red jacket
behind the ladder): false alarm, and the ladder is reported NOT OK. On the robot the depth
image could tell a thing behind the ladder from a thing on it; that check is not written. The block is seen edge-on, is in deep shadow, is smaller
than MIN_SIDE_PX in the image (far away), or the rail's edges are not found (rail against a
background of the same brightness): missed. Also missed: the plate seen against something
dark that touches it in the picture (d31: a black-and-yellow bollard; d39: a black pole);
plate and background are then one ragged region. A second pass with a lower black limit (25)
was tried on the 73 photos and recovered neither, so it is not in the code. So a hit only ever makes the verdict stricter,
and no hit is not a clearance. What a hit does to the verdict: ssp/walkby.py and the Java rules.

Counts on the photos, per box, before and after rules 3 to 5: PROGRESS.md. Not measured on
the robot's camera when this was written. CONFIRM every number there.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

RED_HUE = 6                 # OpenCV hue units either side of 0. Block: 0..5; floor tiles and orange: 7 and more
RED_SAT_MIN = 140           # block: 166..255
RED_VAL_MIN = 80            # block: 143..217. CONFIRM in shadow
BLACK_VAL_MAX = 45          # plate: 6..14 (39 with reflections); dark carpet: 55..69. CONFIRM on the robot camera
WHITE_VAL_MIN = 150         # the words on the plate. CONFIRM
WHITE_SAT_MAX = 90          # CONFIRM
MIN_AREA_FRAC = 0.0008      # part area / ladder box area. CONFIRM
MAX_AREA_FRAC = 0.25        # a "block" larger than this share of the ladder's box is background. CONFIRM
MIN_SIDE_PX = 8             # shorter side of a part in the image. CONFIRM
MAX_ASPECT = 4.0            # longer side / shorter side: the block is a short box, not a strip. CONFIRM
SOLIDITY_MIN = 0.8          # part area / area of its convex hull. Before 29 Nov 02:00 the test was 0.6 of the
                            # rotated rectangle, which a block seen at an angle (a parallelogram) failed. CONFIRM
WORDS_MIN, WORDS_MAX = 0.01, 0.35   # plate: bright fraction inside the block's convex hull (measured 0.04..0.05). CONFIRM
RED_PLAIN_MAX = 0.04        # a red side has at most this bright fraction inside its hull; a red sticker with white letters has more. CONFIRM
RAIL_REACH = 1.5            # the rail is looked for this many block lengths around the block. CONFIRM
RAIL_BEYOND = 0.4           # ... and its edges must pass the block by this many block lengths on both sides. CONFIRM
RAIL_ANGLE_TOL_DEG = 8.0    # edge pieces within this angle are one edge. CONFIRM

# What a hit becomes in the protocol (decided by Oguz on 29 Nov: a ladder with the block is not
# usable, directly). TAG_ITEM_ID is a row of its own, added to the Java protocol on branch
# oguz/nav ("Z4 Sperrkennzeichnung", hard; CONFIRM with Paul and Mara: this touches their code).
# A jar that does not know that row (the team's own build) gets the fallback: a DEFECT on row Z1
# (RAILS_NO_PATCH, "Keine Flickung oder Bandage am Holm"), the one hard row of theirs that is
# about a foreign object fixed around a rail. Either way a hard DEFECT with confidence >= 0.8 is
# NOT_OK ("Leiter sofort aussondern") by the team's rule, and the remark is printed on the form.
TAG_ITEM_ID = "OUT_OF_USE_TAG"
TAG_ITEM_FALLBACK = "RAILS_NO_PATCH"
# Measured on the 73 photos before the rail rule (whole image, judged by eye on thumbnails): 47
# photos flagged, all 47 show the block; none of the 20 photos without a block flagged. Zero false
# alarms in 20 photos bounds the false-alarm rate at about 15 % (rule of three, 95 %). 0.9 is our
# reading of that, not a model's number. Phone photos, the rooms of the course. CONFIRM
TAG_CONFIDENCE = 0.9


@dataclass
class TagBlock:
    box: tuple[int, int, int, int]      # x0, y0, x1, y1 in the image
    area_px: int
    face: str                           # "red" | "black" | "red+black"
    on_rail: bool = False
    rail_angle_deg: float | None = None  # direction of the rail in the image, 0 = to the right, 90 = straight up
    detail: str = ""

    def describe(self) -> str:
        what = {"black": "black plate with a red rim and bright lettering", "red": "red block",
                "red+black": "red clip with a black plate"}[self.face]
        return f"{what}, {self.box[2] - self.box[0]} x {self.box[3] - self.box[1]} px"


def _shape_ok(mask: np.ndarray, box_area: float) -> tuple[bool, float]:
    """(the region is a compact block of plausible size, its area)."""
    area = float(mask.sum())
    if area < MIN_AREA_FRAC * box_area or area > MAX_AREA_FRAC * box_area:
        return False, area
    pts = cv2.findNonZero(mask.astype(np.uint8))
    (_, _), (rw, rh), _ = cv2.minAreaRect(pts)
    short, long_ = min(rw, rh), max(rw, rh)
    hull = cv2.contourArea(cv2.convexHull(pts))
    return bool(short >= MIN_SIDE_PX and long_ / short <= MAX_ASPECT and hull > 0 and area / hull >= SOLIDITY_MIN), area


def _candidates(hsv: np.ndarray) -> list[tuple[int, list[int], str]]:
    """Blocks of the tag's colours in an HSV image: (area, [x0, y0, x1, y1], face).

    Every red region is a seed. Around it (one region size in every direction) the largest
    black region that touches it is the plate: if the plate is a compact block with bright
    lettering inside, plate and seed are one block ("red+black", or "black" when the red is
    only a rim). Otherwise the red region alone is tested ("red": the clip seen from behind)."""
    H, W = hsv.shape[:2]
    box_area = float(H * W)
    k = max(3, round(0.004 * max(H, W)) | 1)
    red = (cv2.inRange(hsv, (0, RED_SAT_MIN, RED_VAL_MIN), (RED_HUE, 255, 255))
           | cv2.inRange(hsv, (180 - RED_HUE, RED_SAT_MIN, RED_VAL_MIN), (179, 255, 255)))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    black = hsv[..., 2] < BLACK_VAL_MAX
    white = (hsv[..., 2] > WHITE_VAL_MIN) & (hsv[..., 1] < WHITE_SAT_MAX)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(red, connectivity=8)
    taken = np.zeros((H, W), bool)
    out = []
    for i in sorted(range(1, n), key=lambda j: -stats[j, cv2.CC_STAT_AREA]):
        if stats[i, cv2.CC_STAT_AREA] < 0.1 * MIN_AREA_FRAC * box_area:
            break
        bx, by, bw, bh = (int(stats[i, c]) for c in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        g = max(bw, bh)
        a, b, c, d = max(0, bx - g), max(0, by - g), min(W, bx + bw + g), min(H, by + bh + g)
        seed = lab[b:d, a:c] == i
        if taken[b:d, a:c][seed].mean() > 0.5:
            continue                                            # part of a block found from a larger seed
        # The plate: the largest black region that touches the seed and does not run out of the window
        # (dark background does). It is judged on its own shape; the lettering is closed over first.
        dark = cv2.morphologyEx(black[b:d, a:c].astype(np.uint8), cv2.MORPH_CLOSE, np.ones((2 * k + 1, 2 * k + 1), np.uint8))
        nb, labb, stb, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
        near = cv2.dilate(seed.astype(np.uint8), np.ones((2 * k + 1, 2 * k + 1), np.uint8)) > 0
        face, comp, area = None, None, 0.0
        for j in sorted(set(int(v) for v in labb[near]) - {0}, key=lambda j: -stb[j, cv2.CC_STAT_AREA]):
            plate = labb == j
            if int(plate[0].any()) + int(plate[-1].any()) + int(plate[:, 0].any()) + int(plate[:, -1].any()) >= 2:
                continue
            ok, plate_area = _shape_ok(plate, box_area)
            if not ok:
                continue
            hull = np.zeros(plate.shape, np.uint8)
            cv2.fillConvexPoly(hull, cv2.convexHull(cv2.findNonZero(plate.astype(np.uint8))), 1)
            words = float((white[b:d, a:c] & (hull > 0)).sum()) / max(1.0, float(hull.sum()))
            if WORDS_MIN <= words <= WORDS_MAX:
                if taken[b:d, a:c][plate].mean() > 0.5:          # this plate is a block already: the seed is its other rim
                    ys, xs = np.nonzero(seed)
                    for blk in out:
                        if blk[1][0] <= a + xs.mean() + g and blk[1][2] >= a + xs.mean() - g and blk[1][1] <= b + ys.mean() + g and blk[1][3] >= b + ys.mean() - g:
                            blk[1][:] = [min(blk[1][0], a + int(xs.min())), min(blk[1][1], b + int(ys.min())),
                                         max(blk[1][2], a + int(xs.max()) + 1), max(blk[1][3], b + int(ys.max()) + 1)]
                            break
                    face = "merged"
                    break
                comp, area = plate | seed, plate_area + float(seed.sum())
                face = "red+black" if seed.sum() >= 0.15 * plate_area else "black"
                break
        if face == "merged":
            taken[b:d, a:c] |= seed
            continue
        if face is None:
            comp = seed
            ok, area = _shape_ok(comp, box_area)
            if ok:
                # The clip's red sides are plain. Red with bright lettering on it is something else: on
                # the photos d24 and d32 the maker's red sticker ("STIER") on the rail of the platform ladder.
                hull = np.zeros(comp.shape, np.uint8)
                cv2.fillConvexPoly(hull, cv2.convexHull(cv2.findNonZero(comp.astype(np.uint8))), 1)
                lettering = float((white[b:d, a:c] & (hull > 0)).sum()) / max(1.0, float(hull.sum()))
                ok = lettering <= RED_PLAIN_MAX
            face = "red" if ok else None
        if face is None:
            continue
        ys, xs = np.nonzero(comp)
        taken[b:d, a:c] |= comp
        out.append((int(area), [a + int(xs.min()), b + int(ys.min()), a + int(xs.max()) + 1, b + int(ys.max()) + 1], face))
    return out


def rail_through(bgr: np.ndarray, box) -> tuple[bool, float | None]:
    """(straight edges run through the box and on beyond it on both sides, their direction in degrees).

    Edges (Canny) in a window RAIL_REACH block lengths around the box; straight pieces (Hough)
    that cross the box's footprint are grouped by direction; a group is a rail if its pieces
    reach RAIL_BEYOND block lengths past the box on one side and on the other."""
    h, w = bgr.shape[:2]
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    long_ = max(bw, bh)
    g = int(RAIL_REACH * long_)
    a, b, c, d = max(0, x0 - g), max(0, y0 - g), min(w, x1 + g), min(h, y1 + g)
    grey = cv2.GaussianBlur(cv2.cvtColor(bgr[b:d, a:c], cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.Canny(grey, 40, 120)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=max(12, int(0.3 * long_)),
                            minLineLength=max(10, int(0.5 * long_)), maxLineGap=max(3, int(0.15 * long_)))
    if lines is None:
        return False, None
    cx, cy = (x0 + x1) / 2 - a, (y0 + y1) / 2 - b
    groups: list[list[float]] = []          # [angle, least t, greatest t, least offset, greatest offset] of edge pieces through the footprint
    for lx0, ly0, lx1, ly1 in np.asarray(lines, float).reshape(-1, 4):      # (N, 1, 4) in OpenCV 4, (N, 4) in OpenCV 5
        ux, uy = lx1 - lx0, ly1 - ly0
        n = math.hypot(ux, uy)
        if n < 1:
            continue
        ux, uy = ux / n, uy / n
        half_perp = 0.5 * (bw * abs(uy) + bh * abs(ux))        # half the box's width across this direction
        half_along = 0.5 * (bw * abs(ux) + bh * abs(uy))
        ang = math.degrees(math.atan2(-uy, ux)) % 180.0
        if ang >= 90.0 + 45.0 or (ux < 0 and ang < 45.0):      # one sign convention for the normal whichever way the piece was drawn
            ux, uy = -ux, -uy
        off = (lx0 - cx) * (-uy) + (ly0 - cy) * ux             # signed: which side of the block's centre the edge passes
        if abs(off) > half_perp:                               # the edge does not pass through the footprint
            continue
        t0, t1 = sorted(((lx0 - cx) * ux + (ly0 - cy) * uy, (lx1 - cx) * ux + (ly1 - cy) * uy))
        for grp in groups:
            if min(abs(grp[0] - ang), 180.0 - abs(grp[0] - ang)) <= RAIL_ANGLE_TOL_DEG:
                grp[1], grp[2], grp[3], grp[4] = min(grp[1], t0), max(grp[2], t1), min(grp[3], off), max(grp[4], off)
                break
        else:
            groups.append([ang, t0, t1, off, off])
        need = half_along + RAIL_BEYOND * long_
        for grp in groups:
            # Tried and taken out again (29 Nov): also asking for one edge on either side of the block's
            # centre. On the 73 photos it lost two true blocks (d08, d21) and did not remove the one
            # false box it was meant for (d36: a red jacket seen between the rails).
            if grp[1] <= -need and grp[2] >= need:
                return True, round(grp[0], 1)
    return False, None


def find_blocks(bgr: np.ndarray, ladder_box=None, require_rail: bool = True) -> list[TagBlock]:
    """Tag blocks inside ladder_box (x0, y0, x1, y1; None = whole image), largest first.
    require_rail=False returns the candidates that are not on a rail too (on_rail says which)."""
    h, w = bgr.shape[:2]
    x0, y0, x1, y1 = (0, 0, w, h) if ladder_box is None else (
        max(0, int(ladder_box[0])), max(0, int(ladder_box[1])), min(w, int(ladder_box[2])), min(h, int(ladder_box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    blocks = _candidates(cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV))

    found = []
    for area, (bx0, by0, bx1, by1), face in blocks:
        full = (x0 + bx0, y0 + by0, x0 + bx1, y0 + by1)
        on_rail, angle = rail_through(bgr, full)
        if on_rail or not require_rail:
            found.append(TagBlock(full, area, face, on_rail, angle))
    found.sort(key=lambda t: (not t.on_rail, -t.area_px))
    return found


def upright(bgr: np.ndarray, block: TagBlock, margin: float = 0.6) -> np.ndarray:
    """The block and its surroundings, turned so that the rail lies horizontal.

    On the course the lettering runs along the rail and reads from the foot of the ladder
    towards its top (seen on the close-ups d30, d63, d64 of the photo set). The picture is
    therefore turned so that "up the rail" points to the right: the words then read left to
    right. Fails when: the plate is mounted the other way round (the words come out upside
    down), or the rail's direction was not found (the cut is then returned as it is). CONFIRM"""
    x0, y0, x1, y1 = block.box
    m = int(margin * max(x1 - x0, y1 - y0)) + int(0.5 * max(x1 - x0, y1 - y0))
    h, w = bgr.shape[:2]
    a, b, c, d = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
    cut = bgr[b:d, a:c]
    if block.rail_angle_deg is None:
        return cut
    ang = block.rail_angle_deg                    # 0..180, measured counter-clockwise from "to the right"
    if ang > 135.0:                               # a rail lying almost flat, pointing left: turn the short way
        ang -= 180.0
    ch, cw = cut.shape[:2]
    rot = cv2.getRotationMatrix2D((cw / 2, ch / 2), -ang, 1.0)       # clockwise by ang: "up the rail" -> to the right
    cos, sin = abs(rot[0, 0]), abs(rot[0, 1])
    nw, nh = int(ch * sin + cw * cos), int(ch * cos + cw * sin)
    rot[0, 2] += nw / 2 - cw / 2
    rot[1, 2] += nh / 2 - ch / 2
    turned = cv2.warpAffine(cut, rot, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    # Keep the middle: the block with its margin, without the corners the turn filled in.
    keep_w, keep_h = int(2 * m + max(x1 - x0, y1 - y0)), int(m + min(x1 - x0, y1 - y0))
    cx, cy = nw // 2, nh // 2
    return turned[max(0, cy - keep_h // 2): cy + keep_h // 2, max(0, cx - keep_w // 2): cx + keep_w // 2]


def note_for(blocks: list[TagBlock]) -> str | None:
    """The sentence for the run's log, or None when nothing was found."""
    if not blocks:
        return None
    return (f"'DO NOT USE' block: {blocks[0].describe()} on a rail ({len(blocks)} in the ladder's box); "
            "found by colour and shape, the words were not read")


def java_item(blocks: list[TagBlock], photo: str | None, words: str | None = None, confidence: float = TAG_CONFIDENCE,
              item_id: str = TAG_ITEM_ID) -> dict | None:
    """The observation for the Java protocol when the block was found, or None. item_id: the row
    (ssp.java_protocol.tag_item_id() says which one the jar knows). words: what a reader made of
    the lettering, if anything read it. The remark is German: it is printed on the German form."""
    if not blocks and not words:
        return None
    if blocks:
        seen = {"black": "schwarze Platte mit rotem Rand und heller Schrift", "red": "roter Block",
                "red+black": "roter Clip mit schwarzer Platte"}[blocks[0].face]
        how = f"per Farbe und Form erkannt ({seen} am Holm)"
    else:
        how = "vom Bildmodell erkannt"
    read = f'; gelesene Schrift: "{words.strip()[:60]}"' if words and words.strip() else "; Schrift nicht gelesen"
    return {"id": item_id, "finding": "DEFECT", "confidence": confidence,
            "remark": f"Sperrkennzeichnung DO NOT USE am Holm: Leiter ist gesperrt, nicht verwenden ({how}{read})",
            "photo": photo}
