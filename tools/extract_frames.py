#!/usr/bin/env python3
"""bag -> a folder of plain files: colour, depth, clouds, IMU, and how they pair up in time.

    python tools/extract_frames.py bags/<name> [out/bag/<name>] [--every 3] [--start 0] [--end 10]

Writes:
    colour/000123.png   8-bit RGB, as recorded (not undistorted)
    depth/000123.png    uint16, raw sensor units (see meta.json: depth_scale_m), NOT aligned to colour
    cloud/000045.npy    structured array: x y z intensity ring t
                        t = seconds relative to the first point of that scan (float32)
    frames.csv          one row per colour frame kept: its stamp, the nearest depth image and the
                        nearest cloud, and the time offsets to them (seconds; depth - colour, cloud - colour)
    clouds.csv          one row per cloud: stamp of its first point, number of points, duration
    imu.csv             stamp, orientation (x y z w), angular velocity, linear acceleration
    meta.json           both intrinsics, the depth-to-colour extrinsic, frame names, depth scale

Index numbers are positions in the bag (colour frame 123 is the 124th colour message), so
they stay the same whatever --every or the time window is. Pure Python, no ROS import.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import bagio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _nearest(sorted_stamps: list[float], t: float) -> int:
    i = bisect.bisect_left(sorted_stamps, t)
    if i == 0:
        return 0
    if i == len(sorted_stamps):
        return len(sorted_stamps) - 1
    return i if sorted_stamps[i] - t < t - sorted_stamps[i - 1] else i - 1


def extract(bag: Path, out: Path, cfg: dict, every: int = 1, start: float = 0.0, end: float | None = None,
            clouds: bool = True) -> dict:
    topics, frames = cfg["topics"], cfg["frames"]
    for sub in ("colour", "depth", "cloud"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    with bagio.open_bag(bag, cfg.get("custom_types")) as reader:
        t0 = reader.start_time * 1e-9
        lo, hi = t0 + start, (t0 + end if end is not None else float("inf"))

        # Pass 1: stamps of every colour, depth and cloud message (headers only are not available
        # separately, so this reads the messages; the depth and cloud passes below reuse the order).
        colour_info = depth_info = None
        for _, m in bagio.messages(reader, topics["colour_info"]):
            colour_info = bagio.camera_info(m)
            break
        for _, m in bagio.messages(reader, topics["depth_info"]):
            depth_info = bagio.camera_info(m)
            break
        static = bagio.static_transforms(reader, topics["tf_static"])
        T_colour_depth = bagio.chain(static, frames["depth"], frames["colour"])

        # Depth: keep every image in the window in memory-light form (stamp only) and write the
        # ones that a kept colour frame points to.
        depth_stamps, depth_index = [], []
        for i, (t, _) in enumerate(bagio.messages(reader, topics["depth"])):
            depth_stamps.append(t)
            depth_index.append(i)
        cloud_rows, cloud_stamps, cloud_index = [], [], []
        if clouds:
            for i, (t, m) in enumerate(bagio.messages(reader, topics["cloud"])):
                if not lo <= t <= hi:
                    continue
                pts = bagio.cloud_array(m)
                time_field = next((n for n in ("timestamp", "time", "t") if n in pts.dtype.names), None)
                abs_t = pts[time_field].astype(np.float64) if time_field else np.zeros(len(pts))
                first = float(abs_t.min()) if time_field and len(pts) else t
                arr = np.zeros(len(pts), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "<f4"),
                                                ("ring", "<u2"), ("t", "<f4")])
                for name in ("x", "y", "z", "intensity", "ring"):
                    if name in pts.dtype.names:
                        arr[name] = pts[name]
                arr["t"] = (abs_t - first) if time_field else 0.0
                np.save(out / "cloud" / f"{i:06d}.npy", arr)
                cloud_stamps.append(first)
                cloud_index.append(i)
                cloud_rows.append({"cloud": f"{i:06d}", "stamp": f"{first:.6f}", "header_stamp": f"{t:.6f}",
                                   "points": len(arr), "duration": f"{float(arr['t'].max()) if len(arr) else 0:.4f}",
                                   "has_point_time": int(bool(time_field))})

        frame_rows, wanted_depth = [], set()
        for i, (t, m) in enumerate(bagio.messages(reader, topics["colour"])):
            if i % every or not lo <= t <= hi:
                continue
            rgb = bagio.image_array(m)
            cv2.imwrite(str(out / "colour" / f"{i:06d}.png"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            row = {"colour": f"{i:06d}", "stamp": f"{t:.6f}", "t_rel": f"{t - t0:.3f}"}
            if depth_stamps:
                k = _nearest(depth_stamps, t)
                wanted_depth.add(depth_index[k])
                row.update(depth=f"{depth_index[k]:06d}", depth_dt=f"{depth_stamps[k] - t:+.4f}")
            if cloud_stamps:
                k = _nearest(cloud_stamps, t)
                row.update(cloud=f"{cloud_index[k]:06d}", cloud_dt=f"{cloud_stamps[k] - t:+.4f}")
            frame_rows.append(row)

        for i, (t, m) in enumerate(bagio.messages(reader, topics["depth"])):
            if i in wanted_depth:
                cv2.imwrite(str(out / "depth" / f"{i:06d}.png"), bagio.image_array(m))

        imu_rows = []
        for t, m in bagio.messages(reader, topics["imu"]):
            if lo <= t <= hi:
                q, w, a = m.orientation, m.angular_velocity, m.linear_acceleration
                imu_rows.append([f"{t:.6f}", q.x, q.y, q.z, q.w, w.x, w.y, w.z, a.x, a.y, a.z])

    def write_csv(name: str, rows: list[dict]) -> None:
        if rows:
            with open(out / name, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)

    write_csv("frames.csv", frame_rows)
    write_csv("clouds.csv", cloud_rows)
    with open(out / "imu.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["stamp", "qx", "qy", "qz", "qw", "wx", "wy", "wz", "ax", "ay", "az"])
        w.writerows(imu_rows)
    meta = {
        "bag": bag.name, "bag_start": t0, "every": every, "window_s": [start, end],
        "colour": colour_info, "depth": depth_info,
        "depth_scale_m": cfg.get("depth_scale_m", 0.001), "depth_aligned_to_colour": False,
        "T_colour_depth": None if T_colour_depth is None else T_colour_depth.tolist(),
        "T_colour_depth_meaning": "p_colour = T @ p_depth, both in optical frames (x right, y down, z forward)",
        "frames": frames,
        "cloud_fields": "x y z intensity ring t (t: seconds from the first point of the scan)",
        "counts": {"colour": len(frame_rows), "depth": len(wanted_depth), "cloud": len(cloud_rows), "imu": len(imu_rows)},
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bag")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--config", default=str(ROOT / "config" / "bag.yaml"))
    ap.add_argument("--every", type=int, default=1, help="keep every Nth colour frame")
    ap.add_argument("--start", type=float, default=0.0, help="seconds from the start of the bag")
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--no-clouds", action="store_true")
    a = ap.parse_args()
    bag = Path(a.bag)
    out = Path(a.out) if a.out else ROOT / "out" / "bag" / bag.name
    meta = extract(bag, out, bagio.load_config(a.config), a.every, a.start, a.end, clouds=not a.no_clouds)
    print(f"{out}: {meta['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
