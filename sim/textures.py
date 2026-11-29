"""Textures for the mock site, written as PNG files: ArUco tags, inspection labels, the floor.

The inspection label is our own drawing. It follows what nesseler's photos show in general
(a narrow label on the rail with a round inspection sticker and a year x month grid for the
next inspection) but it is not a copy of a real label, and a model that reads these labels
has not been shown to read real ones.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from . import layout as L

PX_PER_M = 10000          # label and tag textures: 0.1 mm per pixel
GRID_YEARS = 3


def aruco_dictionary():
    return cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, L.ARUCO_DICT))


def tag_image(aruco_id: int) -> np.ndarray:
    """Square sticker: black ArUco marker with a white border, grey scale."""
    side = int(L.TAG_SIZE * PX_PER_M)
    marker = int(side * L.TAG_MARKER_FRACTION)
    img = np.full((side, side), 255, np.uint8)
    o = (side - marker) // 2
    img[o:o + marker, o:o + marker] = cv2.aruco.generateImageMarker(aruco_dictionary(), aruco_id, marker)
    return img


def _text(img, s, org, scale, color=(20, 20, 20), thick=2):
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


TYPE_NAMES = {"leaning": "Anlegeleiter", "extension": "Schiebeleiter", "sectional": "Steckleiter", "step": "Stehleiter",
              "multipurpose": "Mehrzweckleiter", "platform": "Podestleiter", "stool": "Tritt"}
LABEL_COLOURS = {"aluminium": (30, 140, 240), "steel": (60, 190, 230), "wood": (235, 235, 225), "plastic": (200, 215, 90)}


def label_image(ladder: L.Ladder, site_year: int) -> np.ndarray:
    """Inspection label (BGR), our own design: who made the ladder, its numbers, and when the
    next inspection is due, as a round sticker with a month ring and/or a year x month grid."""
    w, h = int(L.LABEL_SIZE[0] * PX_PER_M), int(L.LABEL_SIZE[1] * PX_PER_M)
    s = ladder.sticker
    img = np.full((h, w, 3), LABEL_COLOURS.get(ladder.material, (30, 140, 240)), np.uint8)
    cv2.rectangle(img, (8, 8), (w - 9, h - 9), (20, 20, 20), 4)
    if ladder.kind:                                           # generated ladder: full label
        _text(img, ladder.manufacturer or "?", (30, 70), 1.5, thick=4)
        _text(img, TYPE_NAMES.get(ladder.checklist_type, "Leiter"), (30, 125), 1.2, thick=3)
        _text(img, f"Typ {ladder.article_number}", (30, 175), 1.1, thick=2)
        _text(img, f"{ladder.rung_count} Sprossen / {ladder.length_m:.1f} m".replace(".", ","), (30, 222), 1.0, thick=2)
        _text(img, "Inv.-Nr.", (30, 280), 1.0, thick=2)
        if ladder.handwritten:
            cv2.putText(img, ladder.inventory_number, (190, 290), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.8, (120, 30, 20), 4, cv2.LINE_AA)
        else:
            _text(img, ladder.inventory_number, (190, 284), 1.5, thick=4)
    else:
        _text(img, "LEITER / LADDER", (40, 80), 1.6, thick=4)
        _text(img, f"Nr. {ladder.ladder_id}", (40, 170), 2.4, thick=6)
        _text(img, "Naechste Pruefung", (40, 250), 1.5, thick=3)
        _text(img, "next inspection", (40, 300), 1.3, thick=2)

    marked = not s.grid_empty and s.next_month is not None
    variant = ladder.label_variant
    if variant in ("round", "both"):
        # Round inspection sticker: months around the ring, year in the middle, a mark at the month.
        c, r = (w // 2, 520 if variant == "both" else 720), (190 if variant == "both" else 250)
        cv2.circle(img, c, r, (255, 255, 255) if marked else (200, 200, 200), -1)
        cv2.circle(img, c, r, (20, 20, 20), 4)
        if marked:
            for m in range(1, 13):
                a = math.radians(-90 + 30 * (m - 1))
                p = (int(c[0] + 0.79 * r * math.cos(a)) - 22, int(c[1] + 0.79 * r * math.sin(a)) + 14)
                _text(img, str(m), p, 1.0, thick=2)
            a = math.radians(-90 + 30 * (s.next_month - 1))
            tip = (int(c[0] + 0.99 * r * math.cos(a)), int(c[1] + 0.99 * r * math.sin(a)))
            cv2.circle(img, tip, 34, (30, 30, 200), 6)
            _text(img, str(s.next_year), (c[0] - 105, c[1] + 28), 2.2, thick=6)
    if variant in ("grid", "both"):
        # Grid: one row per year, one column per month; the next inspection is crossed.
        x0, y0, cw, ch = 30, (800 if variant == "both" else 480), (w - 60) // 12, (150 if variant == "both" else 220)
        _text(img, "Naechste Pruefung", (x0, y0 - 60), 1.1, thick=2)
        for m in range(12):
            _text(img, str(m + 1), (x0 + m * cw + 6, y0 - 14), 0.9, thick=2)
        for row in range(GRID_YEARS):
            year = site_year + row
            _text(img, str(year), (x0, y0 + row * (ch + 50) + ch + 38), 1.0, thick=2)
            for m in range(12):
                p0 = (x0 + m * cw, y0 + row * (ch + 50))
                p1 = (p0[0] + cw, p0[1] + ch)
                cv2.rectangle(img, p0, p1, (20, 20, 20), 3)
                cv2.rectangle(img, (p0[0] + 3, p0[1] + 3), (p1[0] - 3, p1[1] - 3), (235, 235, 235), -1)
                if marked and year == s.next_year and m + 1 == s.next_month:
                    cv2.line(img, (p0[0] + 5, p0[1] + 5), (p1[0] - 5, p1[1] - 5), (0, 0, 0), 9)
                    cv2.line(img, (p0[0] + 5, p1[1] - 5), (p1[0] - 5, p0[1] + 5), (0, 0, 0), 9)
    if s.dirty:
        img = _smear_dirt(img, seed=ladder.aruco_id)
    if s.torn:                                                # everything below the header is gone
        tear = np.array([[0, 330], [w // 3, 390], [2 * w // 3, 340], [w, 410], [w, h], [0, h]], np.int32)
        cv2.fillPoly(img, [tear], (150, 152, 154))
    return img


def pictogram_image() -> np.ndarray:
    """Strip of user-instruction pictograms (BGR): our own symbols, not a copy of a standard sheet."""
    w, h = int(0.06 * PX_PER_M), int(0.20 * PX_PER_M)
    img = np.full((h, w, 3), 250, np.uint8)
    for k in range(4):
        y = 40 + k * 490
        cv2.rectangle(img, (40, y), (w - 40, y + 440), (170, 110, 30), -1)
        cv2.rectangle(img, (40, y), (w - 40, y + 440), (20, 20, 20), 4)
        cx, cy = w // 2, y + 220
        if k == 0:                                            # read the instructions
            cv2.rectangle(img, (cx - 120, cy - 140), (cx + 120, cy + 140), (255, 255, 255), -1)
            for j in range(5):
                cv2.line(img, (cx - 90, cy - 90 + j * 45), (cx + 90, cy - 90 + j * 45), (60, 60, 60), 8)
        elif k == 1:                                          # ladder against a wall
            cv2.line(img, (cx + 130, cy - 160), (cx + 130, cy + 160), (255, 255, 255), 14)
            cv2.line(img, (cx - 90, cy + 160), (cx + 120, cy - 150), (255, 255, 255), 14)
            cv2.line(img, (cx - 150, cy + 160), (cx + 150, cy + 160), (255, 255, 255), 10)
        elif k == 2:                                          # maximum load
            cv2.circle(img, (cx, cy - 60), 60, (255, 255, 255), -1)
            cv2.rectangle(img, (cx - 70, cy + 10), (cx + 70, cy + 160), (255, 255, 255), -1)
            _text(img, "150", (cx - 62, cy + 115), 1.4, (60, 60, 60), 4)
        else:                                                 # do not overreach
            cv2.circle(img, (cx, cy), 150, (40, 40, 220), 18)
            cv2.line(img, (cx - 105, cy - 105), (cx + 105, cy + 105), (40, 40, 220), 18)
    return img


def _smear_dirt(img: np.ndarray, seed: int) -> np.ndarray:
    """Mud and cement splashes that hide most of the round sticker and the grid."""
    rng = np.random.default_rng(seed)
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.float32)
    for _ in range(70):
        c = (int(rng.uniform(0, w)), int(rng.uniform(0.25 * h, h)))
        axes = (int(rng.uniform(40, 170)), int(rng.uniform(30, 120)))
        cv2.ellipse(mask, c, axes, float(rng.uniform(0, 180)), 0, 360, float(rng.uniform(0.6, 1.0)), -1)
    mask = np.clip(cv2.GaussianBlur(mask, (0, 0), 14), 0, 1)[..., None]
    mud = np.empty_like(img)
    mud[:] = (60, 80, 100)
    mud = np.clip(mud + rng.normal(0, 14, img.shape), 0, 255)
    return (img * (1 - mask) + mud * mask).astype(np.uint8)


def _noise_surface(rng, size: int, base: tuple[int, int, int], grain: float, blotch: float) -> np.ndarray:
    fine = rng.normal(0, grain, (size, size))
    coarse = cv2.resize(rng.normal(0, 1, (size // 32, size // 32)), (size, size), interpolation=cv2.INTER_CUBIC)
    v = fine + blotch * coarse
    return np.clip(np.array(base, np.float32)[None, None, :] + v[..., None], 0, 255).astype(np.uint8)


def surface_images() -> dict[str, np.ndarray]:
    """Surface textures (BGR). Only the floor is textured: MuJoCo smears a 2D or cube texture along
    the sides of long boxes, so walls and obstacles use plain materials."""
    rng = np.random.default_rng(0)
    floor = _noise_surface(rng, 1024, (118, 120, 122), 7, 9)
    for _ in range(60):                                   # stains and scuffs on the screed
        c = (int(rng.uniform(0, 1024)), int(rng.uniform(0, 1024)))
        cv2.circle(floor, c, int(rng.uniform(4, 30)), [int(rng.uniform(85, 140))] * 3, -1)
    floor = cv2.GaussianBlur(floor, (0, 0), 1.2)

    return {"floor": floor}



def construction_images() -> dict[str, np.ndarray]:
    """Textures of the construction-site style (BGR): screed floor, fair-faced concrete with
    formwork joints and tie holes, big-bag weave, plywood. All generated; no photo is used."""
    rng = np.random.default_rng(7)
    floor = _noise_surface(rng, 1024, (112, 116, 120), 6, 12)
    stains = np.zeros((1024, 1024), np.float32)
    for _ in range(18):                                    # damp patches and cement slurry: grey, soft-edged
        c = (int(rng.uniform(0, 1024)), int(rng.uniform(0, 1024)))
        cv2.ellipse(stains, c, (int(rng.uniform(20, 90)), int(rng.uniform(12, 50))), float(rng.uniform(0, 180)), 0, 360,
                    float(rng.choice([-28.0, -16.0, 18.0])), -1)
    stains = cv2.GaussianBlur(stains, (0, 0), 14)
    floor = np.clip(floor.astype(np.float32) + stains[..., None], 0, 255).astype(np.uint8)
    for _ in range(12):                                    # hairline cracks
        pts = np.cumsum(rng.normal(0, 9, (25, 2)), axis=0) + rng.uniform(0, 1024, 2)
        cv2.polylines(floor, [pts.astype(np.int32)], False, (78, 80, 82), 1, cv2.LINE_AA)
    floor = cv2.GaussianBlur(floor, (0, 0), 1.0)

    concrete = _noise_surface(rng, 512, (150, 152, 154), 7, 10)
    for x in range(0, 512, 256):                          # formwork panel joints and tie holes
        cv2.line(concrete, (x, 0), (x, 511), (118, 120, 122), 3)
    for y in range(0, 512, 128):
        cv2.line(concrete, (0, y), (511, y), (132, 134, 136), 2)
    for x in range(64, 512, 128):
        for y in range(64, 512, 128):
            cv2.circle(concrete, (x, y), 5, (85, 86, 88), -1)
    for _ in range(25):                                   # runs and stains
        x0 = int(rng.uniform(0, 512))
        cv2.line(concrete, (x0, int(rng.uniform(0, 200))), (x0 + int(rng.normal(0, 6)), int(rng.uniform(250, 512))),
                 (135, 137, 139), int(rng.uniform(2, 7)))
    concrete = cv2.GaussianBlur(concrete, (0, 0), 0.8)

    weave = np.full((256, 256, 3), (226, 230, 230), np.uint8)
    for k in range(0, 256, 6):
        cv2.line(weave, (k, 0), (k, 255), (204, 208, 208), 2)
        cv2.line(weave, (0, k), (255, k), (212, 216, 216), 1)
    for x in (40, 216):                                   # lifting straps
        cv2.rectangle(weave, (x - 10, 0), (x + 10, 255), (60, 120, 200), -1)
    weave = np.clip(weave.astype(np.int16) + rng.normal(0, 4, weave.shape).astype(np.int16), 0, 255).astype(np.uint8)

    ply = np.zeros((512, 512, 3), np.uint8)
    rows = np.arange(512)[:, None] + 18 * np.sin(np.arange(512)[None, :] / 37.0) + rng.normal(0, 2, (512, 512))
    grain = 0.5 + 0.5 * np.sin(rows / 4.5)
    for ch, (lo, hi) in enumerate(((70, 110), (125, 165), (170, 215))):   # B, G, R of a light softwood
        ply[..., ch] = (lo + (hi - lo) * grain).astype(np.uint8)
    return {"site_floor": floor, "concrete": concrete, "weave": weave, "plywood": cv2.GaussianBlur(ply, (0, 0), 0.8)}


def sign_images() -> dict[str, np.ndarray]:
    """Site signs (BGR, 256 x 256), drawn: no photo, no logo."""
    out = {}
    img = np.full((256, 256, 3), 245, np.uint8)            # warning triangle
    tri = np.array([[128, 22], [236, 214], [20, 214]], np.int32)
    cv2.fillPoly(img, [tri], (0, 205, 255)); cv2.polylines(img, [tri], True, (20, 20, 20), 9, cv2.LINE_AA)
    cv2.rectangle(img, (118, 80), (138, 160), (20, 20, 20), -1); cv2.circle(img, (128, 186), 11, (20, 20, 20), -1)
    out["sign_warning"] = img
    img = np.full((256, 256, 3), 245, np.uint8)            # helmet mandatory: blue disc, white helmet
    cv2.circle(img, (128, 128), 112, (170, 90, 0), -1)
    cv2.ellipse(img, (128, 140), (62, 52), 0, 180, 360, (255, 255, 255), -1); cv2.rectangle(img, (54, 138), (202, 156), (255, 255, 255), -1)
    out["sign_helmet"] = img
    img = np.full((256, 256, 3), 245, np.uint8)            # no entry for unauthorised persons
    cv2.circle(img, (128, 108), 80, (30, 30, 200), 14); cv2.line(img, (72, 52), (184, 164), (30, 30, 200), 14)
    cv2.circle(img, (128, 88), 14, (20, 20, 20), -1); cv2.rectangle(img, (116, 104), (140, 150), (20, 20, 20), -1)
    cv2.putText(img, "BAUSTELLE", (40, 222), cv2.FONT_HERSHEY_DUPLEX, 0.95, (20, 20, 20), 2, cv2.LINE_AA)
    cv2.putText(img, "Zutritt verboten", (34, 246), cv2.FONT_HERSHEY_DUPLEX, 0.6, (20, 20, 20), 1, cv2.LINE_AA)
    out["sign_entry"] = img
    img = np.full((256, 256, 3), (60, 140, 0), np.uint8)   # escape route: white arrow on green
    cv2.arrowedLine(img, (50, 128), (206, 128), (255, 255, 255), 26, cv2.LINE_AA, tipLength=0.45)
    out["sign_exit"] = img
    return out


def write_all(site: L.Site, out_dir: Path) -> dict[str, Path]:
    """Write every texture the scene needs. Returns name -> file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    images = surface_images()
    if getattr(site, "style", "") == "construction":
        images.update(construction_images())
        images.update(sign_images())
    for name, img in images.items():
        files[name] = out_dir / f"{name}.png"
        cv2.imwrite(str(files[name]), img)
    files["pictogram"] = out_dir / "pictogram.png"
    cv2.imwrite(str(files["pictogram"]), pictogram_image())
    for lad in site.ladders:
        files[f"tag_{lad.ladder_id}"] = out_dir / f"tag_{lad.ladder_id}_aruco{lad.aruco_id}.png"
        cv2.imwrite(str(files[f"tag_{lad.ladder_id}"]), tag_image(lad.aruco_id))
        if not lad.sticker.missing:
            files[f"label_{lad.ladder_id}"] = out_dir / f"label_{lad.ladder_id}.png"
            cv2.imwrite(str(files[f"label_{lad.ladder_id}"]), label_image(lad, site.date.year))
    return files
