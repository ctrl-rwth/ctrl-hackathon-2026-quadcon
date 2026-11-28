#!/usr/bin/env python3
"""First look at an extracted bag: pictures a person can check and the numbers behind them.

    python tools/bag_look.py out/bag/<name> [--overlays 285 342 402 744 801 858]

Reads the folder written by tools/extract_frames.py and writes into <folder>/look/:
    contact_sheet.jpg     24 evenly spaced colour frames
    overlay_<frame>.jpg   depth edges (after registration to colour) drawn on the colour image
    lidar_rings.png       elevation angle of every ring, and where each ring meets the floor
    look.json             every number printed below

Numbers: depth validity and nearest range, depth noise on the floor at 1, 2 and 3 m, the camera's
height, pitch and roll from a floor-plane fit, and the LiDAR's ring angles and height.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp.registration import depth_edges, register_depth  # noqa: E402


def _k(info: dict) -> tuple[float, float, float, float]:
    return info["fx"], info["fy"], info["cx"], info["cy"]


def fit_floor(depth_m: np.ndarray, k: tuple[float, float, float, float], rng: np.random.Generator,
              threshold: float = 0.02) -> dict | None:
    """RANSAC plane through the lower third of a depth image (optical frame: x right, y down, z forward).

    Returns the camera's height above that plane, its pitch (+ = looking down) and roll, the
    inlier share, and the plane itself (unit normal pointing up, offset). None if too few points."""
    fx, fy, cx, cy = k
    h, w = depth_m.shape
    v, u = np.mgrid[int(h * 0.62):h:2, 0:w:2]
    z = depth_m[v, u]
    ok = (z > 0.3) & (z < 4.0)
    if ok.sum() < 500:
        return None
    P = np.stack([(u[ok] - cx) * z[ok] / fx, (v[ok] - cy) * z[ok] / fy, z[ok]], 1)
    best = None
    for _ in range(300):
        s = P[rng.choice(len(P), 3, replace=False)]
        n = np.cross(s[1] - s[0], s[2] - s[0])
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        n /= norm
        inliers = np.abs((P - s[0]) @ n) < threshold
        if best is None or inliers.sum() > best.sum():
            best = inliers
    Q = P[best]
    c0 = Q.mean(0)
    n = np.linalg.svd(Q - c0, full_matrices=False)[2][2]
    if n[1] > 0:
        n = -n                                   # up is -y in the optical frame
    return {"height_m": float(abs(c0 @ n)), "pitch_deg": float(np.degrees(np.arctan2(n[2], -n[1]))),
            "roll_deg": float(np.degrees(np.arctan2(n[0], -n[1]))), "inlier_share": float(best.mean()),
            "normal": n.tolist(), "offset": float(-c0 @ n)}


def floor_noise(depth_m: np.ndarray, k, plane: dict) -> dict[str, dict]:
    """Spread of the depth points around the fitted floor plane, in bands of range along the
    optical axis. Measured perpendicular to the plane; the floor is seen at a grazing angle, so
    this is smaller than the error along the ray (divide by sin of the grazing angle)."""
    fx, fy, cx, cy = k
    h, w = depth_m.shape
    v, u = np.mgrid[0:h, 0:w]
    z = depth_m
    P = np.stack([(u - cx) * z / fx, (v - cy) * z / fy, z], -1)
    dist = P @ np.array(plane["normal"]) + plane["offset"]
    out = {}
    for centre in (1.0, 2.0, 3.0):
        band = (z > centre - 0.1) & (z < centre + 0.1) & (np.abs(dist) < 0.06) & (v > h * 0.5)
        if band.sum() > 300:
            r = dist[band]
            r = r - np.median(r)
            grazing = math.atan2(plane["height_m"], centre)
            out[f"{centre:.0f}m"] = {"points": int(band.sum()), "std_perpendicular_mm": float(r.std() * 1000),
                                     "std_along_ray_mm": float(r.std() * 1000 / math.sin(grazing))}
    return out


def overlay(colour_bgr: np.ndarray, depth_raw: np.ndarray, meta: dict) -> tuple[np.ndarray, float]:
    """Colour image with the registered depth edges in yellow. Also returns the share of colour
    pixels that received a depth value."""
    c, d = meta["colour"], meta["depth"]
    reg = register_depth(depth_raw.astype(np.float32) * meta["depth_scale_m"], _k(d), _k(c),
                         (c["width"], c["height"]), np.array(meta["T_colour_depth"]), c["d"])
    # Thin objects are bordered by invalid pixels rather than by a clean jump, so hole borders
    # of everything nearer than 4 m are drawn as well. Registration itself leaves no holes on a
    # surface (see tests), so a hole border here is a real one from the sensor or an occlusion.
    edges = cv2.dilate(depth_edges(reg, hole_border_within_m=4.0).astype(np.uint8), np.ones((2, 2), np.uint8)) > 0
    out = colour_bgr.copy()
    out[edges] = (0, 255, 255)
    return out, float((reg > 0).mean())


def lidar_rings(cloud: np.ndarray) -> dict:
    xyz = np.stack([cloud["x"], cloud["y"], cloud["z"]], 1).astype(np.float64)
    rng = np.linalg.norm(xyz, axis=1)
    ok = rng > 0.1
    el = np.degrees(np.arcsin(xyz[ok, 2] / rng[ok]))
    rings = np.unique(cloud["ring"][ok])
    angles = [float(np.median(el[cloud["ring"][ok] == r])) for r in rings]
    # Floor under the LiDAR: plane through the lowest rings between 0.8 and 2.5 m.
    rxy = np.hypot(xyz[:, 0], xyz[:, 1])
    low = xyz[(cloud["ring"] <= rings[min(8, len(rings) - 1)]) & (rxy > 0.8) & (rxy < 2.5)]
    height = None
    if len(low) > 200:
        c0 = low.mean(0)
        n = np.linalg.svd(low - c0, full_matrices=False)[2][2]
        height = float(abs(c0 @ n))
    az = np.degrees(np.arctan2(xyz[ok, 1], xyz[ok, 0]))
    hist = np.histogram(az, bins=72, range=(-180, 180))[0]
    return {"rings": [int(r) for r in rings], "elevation_deg": angles, "height_above_floor_m": height,
            "empty_azimuth_bins_deg": [int(-180 + 5 * k) for k in range(72) if hist[k] == 0],
            "points": int(len(cloud))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--overlays", nargs="*", type=int, help="colour frame numbers; default: 6 evenly spaced")
    a = ap.parse_args()
    root = Path(a.folder)
    out = root / "look"
    out.mkdir(exist_ok=True)
    meta = json.loads((root / "meta.json").read_text())
    rows = list(csv.DictReader(open(root / "frames.csv", encoding="utf-8")))
    rng = np.random.default_rng(0)
    report: dict = {"frames": len(rows)}

    # Contact sheet
    pick = [rows[i] for i in np.linspace(0, len(rows) - 1, 24).astype(int)]
    tiles = []
    for r in pick:
        im = cv2.resize(cv2.imread(str(root / "colour" / f"{r['colour']}.png")), (480, 270))
        cv2.putText(im, f"{int(r['colour'])}  t={float(r['t_rel']):.1f}s", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        tiles.append(im)
    cv2.imwrite(str(out / "contact_sheet.jpg"), np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, 24, 4)]),
                [cv2.IMWRITE_JPEG_QUALITY, 85])

    # Depth statistics and floor fit over all extracted frames
    dk = _k(meta["depth"])
    valid, nearest, floors, noise = [], [], [], {"1m": [], "2m": [], "3m": []}
    blur = []
    for r in rows:
        d = cv2.imread(str(root / "depth" / f"{r['depth']}.png"), cv2.IMREAD_UNCHANGED).astype(np.float32) * meta["depth_scale_m"]
        v = d[d > 0]
        valid.append(float((d > 0).mean()))
        nearest.append(float(np.percentile(v, 0.1)) if v.size else float("nan"))
        f = fit_floor(d, dk, rng)
        if f and f["inlier_share"] > 0.6:
            floors.append({"frame": r["colour"], **{k: f[k] for k in ("height_m", "pitch_deg", "roll_deg", "inlier_share")}})
            for band, val in floor_noise(d, dk, f).items():
                noise[band].append(val)
        grey = cv2.cvtColor(cv2.imread(str(root / "colour" / f"{r['colour']}.png")), cv2.COLOR_BGR2GRAY)
        blur.append(float(cv2.Laplacian(grey, cv2.CV_64F).var()))
    report["depth"] = {"valid_share_median": float(np.median(valid)), "valid_share_min": float(min(valid)),
                       "nearest_valid_m_min": float(np.nanmin(nearest)), "nearest_valid_m_median": float(np.nanmedian(nearest)),
                       "nearest_definition": "0.1st percentile of the valid pixels of a frame"}
    report["sharpness"] = {"laplacian_variance_median": float(np.median(blur)), "min": float(min(blur)), "max": float(max(blur)),
                           "frames_below_half_median": int(sum(b < 0.5 * np.median(blur) for b in blur))}
    H = np.array([[f["height_m"], f["pitch_deg"], f["roll_deg"]] for f in floors])
    report["floor_fit"] = {"frames_used": len(floors), "of": len(rows),
                           "height_m": {"median": float(np.median(H[:, 0])), "p5": float(np.percentile(H[:, 0], 5)), "p95": float(np.percentile(H[:, 0], 95))},
                           "pitch_deg": {"median": float(np.median(H[:, 1])), "p5": float(np.percentile(H[:, 1], 5)), "p95": float(np.percentile(H[:, 1], 95))},
                           "roll_deg": {"median": float(np.median(H[:, 2])), "p5": float(np.percentile(H[:, 2], 5)), "p95": float(np.percentile(H[:, 2], 95))},
                           "pitch_sign": "+ = camera looks down"} if len(floors) else {"frames_used": 0}
    report["floor_noise"] = {b: {"frames": len(v), "std_perpendicular_mm_median": float(np.median([x["std_perpendicular_mm"] for x in v])),
                                 "std_along_ray_mm_median": float(np.median([x["std_along_ray_mm"] for x in v]))}
                             for b, v in noise.items() if v}

    # Overlays
    wanted = a.overlays or [int(rows[i]["colour"]) for i in np.linspace(0, len(rows) - 1, 8).astype(int)[1:7]]
    by_colour = {int(r["colour"]): r for r in rows}
    report["overlays"] = {}
    for n in wanted:
        r = by_colour.get(n) or min(rows, key=lambda x: abs(int(x["colour"]) - n))
        img, share = overlay(cv2.imread(str(root / "colour" / f"{r['colour']}.png")),
                             cv2.imread(str(root / "depth" / f"{r['depth']}.png"), cv2.IMREAD_UNCHANGED), meta)
        cv2.imwrite(str(out / f"overlay_{r['colour']}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        report["overlays"][r["colour"]] = {"colour_pixels_with_depth": share}

    # LiDAR
    clouds = sorted((root / "cloud").glob("*.npy"))
    if clouds:
        infos = [lidar_rings(np.load(c)) for c in clouds[::max(1, len(clouds) // 12)]]
        el = np.median([i["elevation_deg"] for i in infos if len(i["elevation_deg"]) == len(infos[0]["elevation_deg"])], axis=0)
        heights = [i["height_above_floor_m"] for i in infos if i["height_above_floor_m"]]
        h = float(np.median(heights)) if heights else None
        first_floor = None
        if h:
            down = [e for e in el if e < -1.0]
            first_floor = float(h / math.tan(math.radians(-min(down)))) if down else None
        report["lidar"] = {"rings": len(el), "elevation_deg": [round(float(e), 2) for e in el],
                           "min_deg": float(el.min()), "max_deg": float(el.max()),
                           "matches": "Helios 5515 (about -55..+15 deg)" if el.min() < -40 else "Helios 1615 (about -16..+15 deg)",
                           "height_above_floor_m": h, "floor_first_seen_at_m": first_floor,
                           "empty_azimuth_bins_deg": infos[0]["empty_azimuth_bins_deg"], "points_per_scan": infos[0]["points"]}
        # Plot: a fan of rays, drawn with OpenCV (no matplotlib dependency)
        W, Hh, s, ox, oy = 1000, 520, 110.0, 120, 150
        img = np.full((Hh, W, 3), 255, np.uint8)
        floor_y = int(oy + (h or 0.72) * s)
        cv2.line(img, (0, floor_y), (W, floor_y), (120, 120, 120), 2)
        for e in el:
            a_ = math.radians(e)
            length = 8.0 if e >= -1 else min(8.0, (h or 0.72) / math.sin(-a_))
            cv2.line(img, (ox, oy), (int(ox + length * math.cos(a_) * s), int(oy - length * math.sin(a_) * s)), (60, 60, 200) if e < 0 else (200, 90, 40), 1, cv2.LINE_AA)
        for m in range(0, 9):
            cv2.putText(img, f"{m} m", (int(ox + m * s) - 10, floor_y + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 60), 1)
            cv2.line(img, (int(ox + m * s), floor_y - 4), (int(ox + m * s), floor_y + 4), (60, 60, 60), 1)
        cv2.putText(img, f"{len(el)} rings, {el.min():.1f} .. {el.max():+.1f} deg, LiDAR {h or float('nan'):.2f} m above the floor",
                    (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (20, 20, 20), 2)
        cv2.putText(img, "elevation of each ring: " + " ".join(f"{e:.0f}" for e in el), (20, Hh - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (20, 20, 20), 1)
        cv2.imwrite(str(out / "lidar_rings.png"), img)

    (out / "look.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "overlays"}, indent=1))
    print("overlays:", report["overlays"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
