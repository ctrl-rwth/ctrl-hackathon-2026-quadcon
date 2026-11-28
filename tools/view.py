#!/usr/bin/env python3
"""Replay a recorded folder in the viewer: scans, map, localisation, camera, IMU, as during the drive.

    python tools/view.py out/bag/<name> [--map DIR] [--start S] [--end S] [--every N]
                         [--records records.json] [--detect] [--rrd FILE] [--no-spawn] [--start-pose SPEC]

The folder is one written by tools/extract_frames.py (a real bag) or by the simulator's
recorder (sim/recorder.py). What is drawn and how: ssp/viz.py.

    map          --map DIR, else <folder>/map if it exists, else built here in memory with
                 ssp.mapping.build from the same scans (not saved)
    start pose   --start-pose (map-start, map-end, or X Y YAW_DEG); else, if the map was built from
                 this folder, the map's own pose at the first scan used; else config/nav.yaml
    localising   ssp.localize.Localizer on every scan of the window. --every N sends only every
                 Nth scan and camera frame to the viewer; the localiser still sees every scan,
                 because leaving scans out would change what it does
    truth        simulation only: poses.csv of the folder, put into the map frame with the true
                 pose at the first scan of the drive the map was built from (that drive's
                 poses.csv: this folder, or the folder that holds the map folder). Nothing is fitted
    camera       colour, raw depth, depth registered onto colour and the frustum, if the folder has
                 frames.csv and meta.json; detector boxes only with --detect (Ultralytics, slow)
    tracks       ladder positions and verdicts from --records (records.json of a patrol), static

Writes nothing but the .rrd file: <folder>/view.rrd unless --rrd says otherwise. --no-spawn only
writes the file (headless runs, tests); open it later with `rerun FILE`.

Fails when: the folder has no clouds.csv; the map is not of this place (the localiser then says
INVALID scan after scan, which the view shows); a map built in memory from a long drive takes
minutes (use --end, or build it once with tools/build_map.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ssp import localize, mapping, navconfig, viz  # noqa: E402
from ssp.motion import proper_pose  # noqa: E402


def load_scan(folder: Path, row: dict) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
    """One cloud of the folder: xyz (LiDAR frame), ring per point (None if the file has none) and
    the absolute time of each point. ssp.mapping.Run.scans() drops the ring, so it is read here."""
    a = np.load(folder / "cloud" / f"{row['cloud']}.npy")
    xyz = np.stack([a["x"], a["y"], a["z"]], axis=1).astype(np.float64)
    t = float(row["stamp"]) + a["t"].astype(np.float64)
    ok = np.isfinite(xyz).all(axis=1) & np.isfinite(t)
    ring = a["ring"][ok] if "ring" in (a.dtype.names or ()) else None
    return xyz[ok], ring, t[ok]


def same_drive(built: mapping.Map, folder: Path, stamp: float) -> bool:
    """True if the map was built from this folder and its trajectory covers `stamp`."""
    return built.meta.get("source") == folder.name and len(built.stamps) > 0 and \
        built.stamps[0] - 0.2 <= stamp <= built.stamps[-1] + 0.2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--map", help="map folder (tools/build_map.py); default <folder>/map, else built in memory")
    ap.add_argument("--start", type=float, help="use only scans from this many seconds after the first one")
    ap.add_argument("--end", type=float)
    ap.add_argument("--every", type=int, default=1, help="send every Nth scan and camera frame to the viewer")
    ap.add_argument("--records", help="records.json: ladder tracks with their verdicts")
    ap.add_argument("--detect", action="store_true", help="run the ladder detector on every camera frame shown")
    ap.add_argument("--rrd", help="default: <folder>/view.rrd")
    ap.add_argument("--no-spawn", action="store_true", help="do not open the viewer, only write the .rrd")
    ap.add_argument("--start-pose", nargs="+", metavar="SPEC", help="map-start, map-end, or X Y YAW_DEG")
    ap.add_argument("--config", default=str(navconfig.DEFAULT_PATH))
    a = ap.parse_args()
    folder = Path(a.folder)
    every = max(1, a.every)

    run = mapping.Run.load(folder, a.start, a.end)
    if not len(run):
        raise SystemExit(f"{folder}: no scans in the window")
    map_dir = Path(a.map) if a.map else (folder / "map" if (folder / "map" / "meta.json").is_file() else None)
    if map_dir is not None:
        built = mapping.Map.load(map_dir)
        print(f"map: {map_dir} ({len(built.points)} points)")
    else:
        print(f"map: none in {folder}; building it from {len(run)} scans in memory (not saved) ...")
        t0 = time.perf_counter()
        built = mapping.build(run, progress=lambda k, n: print(f"  map {k}/{n}", flush=True) if k % 500 == 0 else None)
        print(f"  built in {time.perf_counter() - t0:.0f} s, {len(built.points)} points")

    first = load_scan(folder, run.rows[0])
    first_end = float(first[2].max()) if len(first[2]) else float(run.rows[0]["stamp"])
    if a.start_pose:
        start = localize.start_pose(a.start_pose, built)
        start_from = " ".join(a.start_pose)
    elif same_drive(built, folder, first_end):
        start = proper_pose(built.poses[int(np.argmin(np.abs(built.stamps - first_end)))])
        start_from = "the map's own pose at the first scan (same drive)"
    else:
        spec = navconfig.load(a.config)["localisation"]["start_pose"]
        start, start_from = localize.start_pose(spec, built), f"config: {spec}"
    print(f"start pose: {start_from}")
    localizer = localize.Localizer.from_map(built, start, run.imu)

    # Truth, simulation only: both this drive's and the map drive's poses.csv are needed.
    truth = viz.true_poses(folder / "poses.csv")
    map_from_world = None
    if truth is not None:
        map_truth = truth if built.meta.get("source") == folder.name else \
            viz.true_poses(map_dir.parent / "poses.csv") if map_dir is not None else None
        at_start = viz.true_at(map_truth, float(built.stamps[0])) if map_truth is not None and len(built.stamps) else None
        if at_start is not None:
            map_from_world = viz.map_from_world(at_start)
        print("truth: " + ("drawn" if map_from_world is not None else "not drawn: the true path of the map's drive is not known"))

    dataset = None
    if (folder / "frames.csv").is_file() and (folder / "meta.json").is_file():
        from ssp.dataset import Dataset
        dataset = Dataset(folder)
    frames = sorted(dataset.frames, key=lambda f: f.stamp) if dataset else []
    detector = None
    if a.detect and frames:
        from ssp.detector import YoloLadderDetector
        detector = YoloLadderDetector(str(ROOT / "yolov8m-oiv7.pt"))

    rrd = Path(a.rrd) if a.rrd else folder / "view.rrd"
    view = viz.Viewer(rrd, spawn=not a.no_spawn, name=f"ssp_view_{folder.name}")
    scan_ms: list[float] = []
    image_ms: list[float] = []
    t_view = time.perf_counter()
    view.static_map(built.points, built.grid)
    t_first = float(run.rows[0]["stamp"])
    view.at(t_first)
    if a.records:
        records = json.loads(Path(a.records).read_text(encoding="utf-8"))
        view.tracks([{"id": r.get("ladder_id"), "position": r.get("position_map"), "verdict": r.get("verdict")} for r in records])
    if run.imu is not None:
        t_last = float(run.rows[-1]["stamp"]) + 0.2
        st, rate = run.imu.stamps, run.imu.yaw_rate
        keep = (st >= t_first) & (st <= t_last)
        view.imu_samples(st[keep], rate[keep])
    setup_ms = (time.perf_counter() - t_view) * 1e3

    camera = viz.camera_in_lidar()
    fi, shown_frames, valid, loc_ms = 0, 0, 0, []
    while fi < len(frames) and frames[fi].stamp < t_first:
        fi += 1
    for k, row in enumerate(run.rows):
        xyz, ring, t = load_scan(folder, row)
        fix = localizer.update(xyz, t)
        loc_ms.append(fix.runtime_ms)
        valid += fix.valid
        if k % every == 0:
            t0 = time.perf_counter()
            view.at(fix.stamp)
            view.scan(xyz, ring, localizer.last_frame, fix.pose)
            view.robot(fix.pose, camera)
            true_xy = None
            if map_from_world is not None:
                p = viz.true_at(truth, fix.stamp)
                if p is not None:
                    true_xy = tuple((map_from_world @ np.array([p[0], p[1], 1.0]))[:2])
            view.trajectory(fix.pose, true_xy)
            view.quality(fix)
            ms = (time.perf_counter() - t0) * 1e3
            view.runtime("viewer", ms)
            scan_ms.append(ms)
        while fi < len(frames) and frames[fi].stamp <= fix.stamp:
            ref = frames[fi]
            if fi % every == 0:
                rgb = dataset.colour(ref)
                boxes = detector.detect(rgb) if detector else ()
                try:
                    depth, registered = dataset.depth(ref), dataset.depth_in_colour(ref)
                except FileNotFoundError:
                    depth = registered = None
                t0 = time.perf_counter()
                view.at(ref.stamp)
                view.image(rgb, boxes, depth, registered, dataset.colour_k, fix.pose @ camera)
                image_ms.append((time.perf_counter() - t0) * 1e3)
                shown_frames += 1
            fi += 1
        if (k + 1) % 200 == 0:
            print(f"  scan {k + 1}/{len(run)}  valid {valid}  localiser {np.mean(loc_ms[-200:]):.0f} ms", flush=True)
    view.close()
    scans_shown = (len(run) + every - 1) // every
    print(json.dumps({"rrd": str(rrd), "rrd_mb": round(rrd.stat().st_size / 1e6, 2) if rrd.is_file() else None,
                      "scans": len(run), "valid": int(valid), "scans_shown": scans_shown, "camera_frames_shown": shown_frames,
                      "localiser_ms_mean": round(float(np.mean(loc_ms)), 1),
                      "viewer_ms_per_scan": round(float(np.mean(scan_ms or [0.0])), 2),
                      "viewer_ms_per_camera_frame": round(float(np.mean(image_ms)), 2) if image_ms else None,
                      "viewer_setup_ms": round(setup_ms, 1),
                      "start_pose": start_from, "truth": map_from_world is not None}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
