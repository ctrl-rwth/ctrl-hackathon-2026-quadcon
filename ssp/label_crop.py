"""Find the inspection label in an image, crop it and turn it upright. No model, no paid call.

The course labels are orange with a black header, as narrow as the ladder rail, and may be
rotated by 90 degrees (ladder lying on the floor) or upside down. A reader that gets the whole
photo spends most of its pixels on carpet and wall; this module hands it the label only.

Method, in the order the code runs it:

1. Colour: pixels whose hue is orange and whose saturation and brightness are high (HSV).
   Wood and skin have the same hue but lower saturation, which is why saturation is the
   strict term.
2. Shape: connected orange regions, each described by its minimum-area rotated rectangle.
   A label is an elongated, mostly filled rectangle; blobs that are too small, too square,
   too thin or too ragged are dropped.
3. Extent: the black header, the black article bar and the table under it are not part of the
   orange region, so the rectangle is extended along its long axis for as long as the rows
   beyond its end are black or label orange. Orange regions with no black print are dropped.
4. Crop: the rotated rectangle plus a margin is warped to an axis-aligned image.
5. Upright: the warp already puts the long axis vertical, which settles two of the four
   quarter turns; of the remaining two, the one with more black in its top band is kept
   (the header is the largest black block of the label).
6. Small crops are enlarged (Lanczos), so that millimetre text spans more pixels for the reader.
   Enlarging adds no information; it only keeps a model from downscaling a tiny crop further.

A label that is cut by the image border is not returned: it is not the whole label.

When it fails: an orange object of label shape (a cable drum, a warning sign) is taken for a
label; a label in deep shadow or washed out by a lamp falls outside the colour band; a label
seen at a very flat angle has no rectangle of the expected proportions.

Every number below is a guess made on the 20 phone photos of 28 Nov and marked CONFIRM.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

# CONFIRM: all thresholds below were set by looking at data/label_photos, not measured on the robot camera.
HUE_LO, HUE_HI = 8, 14          # OpenCV hue (0..179). Measured on the photos: label 11..14, wood and the
                                # orange 'Layher' print on the rail 15..18
SAT_MIN = 150                   # label orange is saturated; wood and skin are not
VAL_MIN = 110
DARK_VAL_MAX = 75               # "black" of the header
MIN_AREA_FRAC = 0.0004          # orange region area / image area
MIN_LONG_PX = 40                # a label shorter than this has no readable text anyway
ASPECT_MIN, ASPECT_MAX = 1.5, 9.0   # long side / short side of the label rectangle
FILL_MIN = 0.55                 # orange (closed) area / rectangle area
HEADER_MAX_FRAC = 0.60          # the label may continue beyond the orange region by at most this fraction
HEADER_BAND_FRAC = 0.30         # the black header lies within this fraction of the label length from one end
HEADER_DARK_MIN = 0.12          # dark fraction of that band for 'a header is there'
MARGIN_FRAC = 0.06              # margin around the label, relative to its long side
BORDER_TOL_FRAC = 0.02          # the label's rectangle may leave the picture by this share of its length at most. CONFIRM
UPSCALE_LONG_PX = 1280          # crops with a shorter long side are enlarged to this


@dataclass
class LabelCrop:
    image: np.ndarray                 # upright crop, BGR
    corners: np.ndarray               # 4x2, the label rectangle in the source image (no margin)
    long_px: float                    # label length in the source image, pixels
    short_px: float                   # label width in the source image, pixels
    rotation_deg: int                 # rotation applied after the warp: 0, 90, 180, 270
    header_score: float               # dark fraction of the top band of the kept rotation
    header_found: bool                # False: no black band at either end, orientation is a guess
    scale: float                      # enlargement applied to the crop (1.0 = none)
    fill: float                       # orange fraction of the rectangle
    notes: list[str] = field(default_factory=list)


def orange_mask(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (HUE_LO, SAT_MIN, VAL_MIN), (HUE_HI, 255, 255))
    k = max(3, int(round(0.004 * max(bgr.shape[:2]))) | 1)
    # Closing bridges the black text, the grid and the round sticker printed on the orange.
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * k + 1, 2 * k + 1)))


def _warp(bgr: np.ndarray, centre, long_vec, short_vec, long_len: float, short_len: float) -> np.ndarray:
    """Image of the rectangle (centre, axes, side lengths): long axis down, short axis right."""
    c = np.asarray(centre, np.float32)
    lv = np.asarray(long_vec, np.float32) * long_len / 2
    sv = np.asarray(short_vec, np.float32) * short_len / 2
    src = np.array([c - lv - sv, c - lv + sv, c + lv - sv], np.float32)
    w, h = max(2, int(round(short_len))), max(2, int(round(long_len)))
    dst = np.array([[0, 0], [w - 1, 0], [0, h - 1]], np.float32)
    # Outside the picture: flat grey. (Until 29 Nov the border pixels were repeated, which drew long smeared
    # stripes that looked like more label.)
    return cv2.warpAffine(bgr, cv2.getAffineTransform(src, dst), (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(128, 128, 128))


def _label_run(strip_bgr: np.ndarray, from_top: bool) -> int:
    """Rows that still belong to the label (black print or label orange), counted from one end.

    The black header, a black article bar and the table below it are not one orange region, so
    the walk continues over dark rows and over orange rows and stops at the first stretch that
    is neither (bare rail, wood, carpet seen through nothing dark: carpet is handled by the caller).
    """
    hsv = cv2.cvtColor(strip_bgr, cv2.COLOR_BGR2HSV)
    w = hsv.shape[1]
    core = hsv[:, int(0.2 * w): max(int(0.8 * w), int(0.2 * w) + 1)]
    dark = core[..., 2] < DARK_VAL_MAX
    orange = cv2.inRange(core, (HUE_LO, SAT_MIN, VAL_MIN), (HUE_HI, 255, 255)) > 0
    is_label = (dark | orange).mean(axis=1) > 0.5
    has_dark = dark.mean(axis=1) > 0.45
    rows = list(zip(is_label, has_dark))
    rows = rows if from_top else rows[::-1]
    run, gaps, seen_dark = 0, 0, False
    for i, (lab, dk) in enumerate(rows):
        if lab:
            run, gaps, seen_dark = i + 1, 0, seen_dark or bool(dk)
        else:
            gaps += 1
            if gaps > max(2, 0.03 * len(rows)):
                break
    return run if seen_dark else 0          # orange alone beyond the end is another object, not this label


def _dark_fraction(bgr: np.ndarray) -> float:
    return float((cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[..., 2] < DARK_VAL_MAX).mean()) if bgr.size else 0.0


def find_labels(bgr: np.ndarray, max_labels: int = 3) -> list[LabelCrop]:
    """All label candidates in the image, largest first. Empty list: no label found."""
    h, w = bgr.shape[:2]
    mask = orange_mask(bgr)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    found: list[LabelCrop] = []
    order = sorted(range(1, n), key=lambda i: -stats[i, cv2.CC_STAT_AREA])
    for i in order[:12]:
        area = float(stats[i, cv2.CC_STAT_AREA])
        if area < MIN_AREA_FRAC * h * w:
            break
        pts = cv2.findNonZero((lab == i).astype(np.uint8))
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        long_len, short_len = max(rw, rh), min(rw, rh)
        if long_len < MIN_LONG_PX or short_len < 8:
            continue
        aspect, fill = long_len / short_len, area / (rw * rh)
        if not (ASPECT_MIN <= aspect <= ASPECT_MAX) or fill < FILL_MIN:
            continue
        a = np.deg2rad(ang if rw >= rh else ang + 90.0)        # direction of the long axis
        lv, sv = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
        if lv[1] < 0:                                           # long axis points down the image
            lv = -lv
        if sv[0] < 0:
            sv = -sv

        # Extent: walk beyond both ends of the orange while the rows are still label (black or orange).
        ext = HEADER_MAX_FRAC * long_len
        strip = _warp(bgr, (cx, cy), lv, sv, long_len + 2 * ext, short_len)
        e = int(round(ext))
        top_run = _label_run(strip[:e], from_top=False)
        bot_run = _label_run(strip[-e:], from_top=True)
        # A run that fills the whole search window is background (dark carpet), not label.
        top_run = 0 if top_run >= e - 1 else top_run
        bot_run = 0 if bot_run >= e - 1 else bot_run
        c2 = np.array([cx, cy]) + lv * (bot_run - top_run) / 2
        full_len = long_len + top_run + bot_run
        if full_len / short_len > ASPECT_MAX:
            continue
        # The whole label must be in the picture. A label cut by the image border (the robot stands closer
        # than the camera can frame it) is not readable as a label, and its "length" would count a part
        # that is not there: on the bags tour3 and tour4_paul_model the two longest crops (384 and 554 px)
        # were such cut labels, and the walk-by preferred them to complete, smaller ones.
        ends = np.array([c2 - lv * full_len / 2 - sv * short_len / 2, c2 - lv * full_len / 2 + sv * short_len / 2,
                         c2 + lv * full_len / 2 + sv * short_len / 2, c2 + lv * full_len / 2 - sv * short_len / 2])
        tol = BORDER_TOL_FRAC * full_len
        if (ends[:, 0] < -tol).any() or (ends[:, 0] > w - 1 + tol).any() or (ends[:, 1] < -tol).any() or (ends[:, 1] > h - 1 + tol).any():
            continue
        m = MARGIN_FRAC * full_len
        crop = _warp(bgr, c2, lv, sv, full_len + 2 * m, short_len + 2 * m)

        # Upright: the black header is the largest black block and sits near one end. The inner
        # label (without margin, without the outer fifth of the width) is scored.
        mi = int(m)
        inner = crop[mi: crop.shape[0] - mi, mi: crop.shape[1] - mi]
        inner = inner[:, int(0.2 * inner.shape[1]): max(int(0.8 * inner.shape[1]), 1)]
        band = max(2, int(HEADER_BAND_FRAC * inner.shape[0]))
        top_dark, bot_dark = _dark_fraction(inner[:band]), _dark_fraction(inner[-band:])
        header_found = max(top_dark, bot_dark) > HEADER_DARK_MIN
        if not header_found:
            continue        # orange without black print: a sleeve, a rail print, wood. Not a label.
        rot = 0 if top_dark >= bot_dark else 180
        notes = []
        if abs(top_dark - bot_dark) < 0.03:
            notes.append("black at both ends about equal: upright not verified")
        if rot == 180:
            crop = cv2.rotate(crop, cv2.ROTATE_180)

        scale = 1.0
        if crop.shape[0] < UPSCALE_LONG_PX:
            scale = UPSCALE_LONG_PX / crop.shape[0]
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)

        half_l, half_s = lv * full_len / 2, sv * short_len / 2
        corners = np.array([c2 - half_l - half_s, c2 - half_l + half_s, c2 + half_l + half_s, c2 + half_l - half_s])
        # Rotation of the label in the source image, to the nearest quarter turn, for the report.
        tilt = np.rad2deg(np.arctan2(lv[0], lv[1]))             # 0 = long axis vertical
        quarter = int(round(-tilt / 90.0)) * 90 % 360
        found.append(LabelCrop(crop, corners, full_len, short_len, (quarter + rot) % 360,
                               max(top_dark, bot_dark), header_found, round(scale, 2), round(fill, 2), notes))
        if len(found) >= max_labels:
            break
    found.sort(key=lambda c: -(c.long_px * c.short_px) * (1.0 if c.header_found else 0.5))
    return found


def best_label(bgr: np.ndarray) -> LabelCrop | None:
    labels = find_labels(bgr)
    return labels[0] if labels else None


def main() -> None:
    import argparse
    import csv
    import os

    ap = argparse.ArgumentParser(description="Crop the orange inspection label out of images.")
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", required=True, help="folder for the crops and crops.csv")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "crops.csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["image", "found", "crop", "long_px", "short_px", "rotation_deg", "header_found", "scale", "fill"])
        for path in args.images:
            bgr = cv2.imread(path)
            c = best_label(bgr) if bgr is not None else None
            stem = os.path.splitext(os.path.basename(path))[0].replace(" ", "_")
            if c is None:
                wr.writerow([path, 0, "", "", "", "", "", "", ""])
                continue
            name = f"{stem}_crop.jpg"
            cv2.imwrite(os.path.join(args.out, name), c.image, [cv2.IMWRITE_JPEG_QUALITY, 95])
            wr.writerow([path, 1, name, round(c.long_px), round(c.short_px), c.rotation_deg,
                         int(c.header_found), c.scale, c.fill])


if __name__ == "__main__":
    main()
