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


def label_image(ladder: L.Ladder, site_year: int) -> np.ndarray:
    """Inspection label (BGR): header, round sticker with months 1-12, year x month grid."""
    w, h = int(L.LABEL_SIZE[0] * PX_PER_M), int(L.LABEL_SIZE[1] * PX_PER_M)
    s = ladder.sticker
    img = np.full((h, w, 3), (30, 140, 240), np.uint8)             # orange (BGR)
    cv2.rectangle(img, (8, 8), (w - 9, h - 9), (20, 20, 20), 4)
    _text(img, "LEITER / LADDER", (40, 80), 1.6, thick=4)
    _text(img, f"Nr. {ladder.ladder_id}", (40, 170), 2.4, thick=6)
    _text(img, "Naechste Pruefung", (40, 250), 1.5, thick=3)
    _text(img, "next inspection", (40, 300), 1.3, thick=2)

    # Round inspection sticker: months around the ring, year in the middle, a notch at the month.
    c, r = (w // 2, 520), 190
    marked = not s.grid_empty and s.next_month is not None
    cv2.circle(img, c, r, (255, 255, 255) if marked else (60, 150, 235), -1)
    cv2.circle(img, c, r, (20, 20, 20), 4)
    if marked:
        for m in range(1, 13):
            a = math.radians(-90 + 30 * (m - 1))
            p = (int(c[0] + 150 * math.cos(a)) - 22, int(c[1] + 150 * math.sin(a)) + 14)
            _text(img, str(m), p, 1.0, thick=2)
        a = math.radians(-90 + 30 * (s.next_month - 1))
        tip = (int(c[0] + 188 * math.cos(a)), int(c[1] + 188 * math.sin(a)))
        cv2.circle(img, tip, 34, (30, 30, 200), 6)
        _text(img, str(s.next_year), (c[0] - 105, c[1] + 28), 2.2, thick=6)

    # Grid: one row per year, one column per month; the next inspection is crossed.
    x0, y0, cw, ch = 30, 800, (w - 60) // 12, 150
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



def write_all(site: L.Site, out_dir: Path) -> dict[str, Path]:
    """Write every texture the scene needs. Returns name -> file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    for name, img in surface_images().items():
        files[name] = out_dir / f"{name}.png"
        cv2.imwrite(str(files[name]), img)
    for lad in site.ladders:
        files[f"tag_{lad.ladder_id}"] = out_dir / f"tag_{lad.ladder_id}_aruco{lad.aruco_id}.png"
        cv2.imwrite(str(files[f"tag_{lad.ladder_id}"]), tag_image(lad.aruco_id))
        files[f"label_{lad.ladder_id}"] = out_dir / f"label_{lad.ladder_id}.png"
        cv2.imwrite(str(files[f"label_{lad.ladder_id}"]), label_image(lad, site.date.year))
    return files
