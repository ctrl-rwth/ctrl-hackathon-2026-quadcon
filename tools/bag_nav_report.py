#!/usr/bin/env python3
"""Mapping and localisation on recorded bags, without any truth: numbers per bag, and what the scans look like.

    python tools/bag_nav_report.py out/bag/tour3 out/bag/tour4_paul_model ... --out out/nav_real [--tag before]

Per extracted bag folder (clouds, IMU; tools/extract_frames.py):
  1. the path of the whole drive (LiDAR odometry of ssp/mapping.py): length, start-to-end distance
  2. a map from the FIRST half of the drive only
  3. the SECOND half localised against that map, scan by scan (ssp/localize.py), started where the first
     half ended: share of valid fixes, why the others were refused, time per scan
  4. the valid fixes against the whole-drive path at the same times: position and heading difference.
     There is no ground truth on a bag: this is the difference between "where the map of the first half
     says the robot is" and "where the odometry that kept running says it is". Both can be wrong.
  4b. with --gaps 2 5 10: step 3 again with only every Nth scan given to the localiser (a slow computer,
      a stalling bag player): valid share, and whether it lost the pose for good
  5. the scans themselves: points under the floor (mirror images in a shiny floor), the nearest return
     (the blind ring around the LiDAR), how much of the circle has returns (the missing rear sector),
     returns from far beyond the room (through glass)

The registration runs on the number of threads given with --threads (2); pin the process to as many cores
(taskset -c 16,17 python ...) for "time per scan on two cores". Writes <out>/<name>_<tag>.json and
<out>/report_<tag>.md. The half map is written to <out>/<name>/map_first_half_<tag>.

Fails when: the second half leaves what the first half saw (fixes are refused there: that is the
localiser working, and it lowers the valid share); the drive is too short for two halves to overlap.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ssp import localize, mapping  # noqa: E402
from tools.localize_run import localise, summary  # noqa: E402

FLOOR_GHOST_M = 0.10        # a return this far under the floor is not the floor. CONFIRM
FAR_M = 20.0                # further than any wall of the rooms that were recorded. CONFIRM


def yaw_of(T: np.ndarray) -> float:
    return math.atan2(T[1, 0], T[0, 0])


def scan_stats(run: mapping.Run, lidar_height_m: float) -> dict:
    """What the raw scans look like (every 5th scan)."""
    rng = np.random.default_rng(0)
    under, nearest, covered, far, n_points, no_floor = [], [], [], [], [], 0
    for k, scan in enumerate(run.scans()):
        if k % 5:
            continue
        p = scan.xyz[np.isfinite(scan.xyz).all(axis=1)]
        if not len(p):
            continue
        r = np.hypot(p[:, 0], p[:, 1])
        n_points.append(len(p))
        nearest.append(float(np.percentile(r, 1)))
        covered.append(len(np.unique(np.degrees(np.arctan2(p[:, 1], p[:, 0])).astype(int))) / 360.0)
        far.append(float((r > FAR_M).mean()))
        floor = mapping.floor_plane(p, rng)
        if floor is None:
            no_floor += 1
            continue
        height = p @ floor[0] + floor[1]
        under.append(float((height < -FLOOR_GHOST_M).mean()))
    med = lambda v: round(float(np.median(v)), 4) if v else None
    return {"scans_looked_at": len(n_points), "points_per_scan_median": med(n_points),
            "share_of_points_under_the_floor": {"median": med(under), "max": round(max(under), 4) if under else None},
            "nearest_return_m_1st_percentile": {"median": med(nearest), "min": round(min(nearest), 3) if nearest else None},
            "share_of_the_circle_with_returns": {"median": med(covered), "min": round(min(covered), 3) if covered else None},
            "share_of_points_beyond_20_m": {"median": med(far), "max": round(max(far), 4) if far else None},
            "scans_without_a_floor": no_floor}


def with_gaps(run: mapping.Run, built: mapping.Map, every: int) -> dict:
    """The second half again, but the localiser gets only every Nth scan: what a computer that is slower
    than the LiDAR, or a bag player that stalls, does to it (10 Hz LiDAR: N = 5 is a scan every 0.5 s)."""
    loc = localize.Localizer.from_map(built, localize.start_pose("map-end", built), run.imu)
    fixes = [loc.update(scan.xyz, scan.t) for k, scan in enumerate(run.scans()) if k % every == 0]
    valid = [f for f in fixes if f.valid]
    last = max((k for k, f in enumerate(fixes) if f.valid), default=-1)
    return {"every": every, "scans_given": len(fixes), "valid": len(valid), "valid_share": round(len(valid) / max(1, len(fixes)), 4),
            "lost_for_good_after_scan": None if last == len(fixes) - 1 else last + 1}


def one_bag(folder: Path, out: Path, tag: str, threads: int, gaps: tuple = ()) -> dict:
    name = folder.name
    whole = mapping.Run.load(folder)
    t_build = time.perf_counter()
    half_dir = out / name / f"map_first_half_{tag}"
    full = mapping.Map.load(folder / "map") if (folder / "map" / "meta.json").is_file() else mapping.build(whole, threads=threads)
    t0, t1 = float(full.stamps[0]), float(full.stamps[-1])
    half_s = (t1 - t0) / 2.0
    first = mapping.build(mapping.Run.load(folder, None, half_s), threads=threads)
    first.save(half_dir)
    build_s = time.perf_counter() - t_build
    second = mapping.Run.load(folder, half_s, None)
    rows = localise(second, first, localize.start_pose("map-end", first))
    s = summary(rows)

    xy = full.poses[:, :2, 3]
    steps = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    yaw = np.unwrap([yaw_of(T) for T in full.poses])
    ok = [r for r in rows if int(r["valid"])]
    err_m, err_deg = [], []
    for r in ok:
        t = float(r["stamp"])
        if not (t0 <= t <= t1):
            continue
        ref = np.array([np.interp(t, full.stamps, xy[:, 0]), np.interp(t, full.stamps, xy[:, 1])])
        err_m.append(float(np.hypot(float(r["x"]) - ref[0], float(r["y"]) - ref[1])))
        d = float(r["yaw"]) - float(np.interp(t, full.stamps, yaw))
        err_deg.append(abs(math.degrees(math.atan2(math.sin(d), math.cos(d)))))
    q = lambda v, f: round(float(f(v)), 3) if v else None
    return {"bag": name, "tag": tag, "scans": len(full.stamps), "duration_s": round(t1 - t0, 1),
            "path_length_m": round(float(steps.sum()), 2), "start_to_end_m": round(float(np.linalg.norm(xy[-1] - xy[0])), 2),
            "first_half_s": round(half_s, 1), "second_half_scans": s["scans"], "valid_fixes": s["valid"],
            "valid_share": round(1.0 - s["invalid_share"], 4), "refused_because": s["invalid_because"],
            "difference_to_the_whole_drive_path_m": {"rms": q(err_m, lambda v: np.sqrt(np.mean(np.square(v)))), "median": q(err_m, np.median),
                                                     "max": q(err_m, np.max), "fixes_compared": len(err_m)},
            "heading_difference_deg": {"median": q(err_deg, np.median), "max": q(err_deg, np.max)},
            "ms_per_scan": {k: round(v, 1) for k, v in s["runtime_ms"].items()},
            "scans_per_second_the_localiser_holds": round(1000.0 / s["runtime_ms"]["95th_percentile"], 1),
            "inlier_share_median": round(s["inlier_share"]["median"], 3), "threads": threads,
            "half_map_build_s": round(build_s, 1), "with_scans_dropped": [with_gaps(second, first, n) for n in gaps],
            "scan_stats": scan_stats(whole, float(full.lidar_height_m))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default=str(ROOT / "out" / "nav_real"))
    ap.add_argument("--tag", default="before")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--gaps", type=int, nargs="*", default=[], help="also localise with only every Nth scan, e.g. --gaps 2 5 10")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for f in a.folders:
        r = one_bag(Path(f), out, a.tag, a.threads, tuple(a.gaps))
        (out / f"{r['bag']}_{a.tag}.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
        results.append(r)
        print(json.dumps({k: v for k, v in r.items() if k != "scan_stats"}), flush=True)
    lines = [f"# Mapping and localisation on recorded bags ({a.tag}, {a.threads} threads)", "",
             "| Bag | Scans | Path m | Start to end m | Valid fixes in the 2nd half | Difference to the whole-drive path: median / rms / max m | Heading median / max deg | ms per scan: median / 95 % / max | Scans/s held (95 %) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        d, h, ms = r["difference_to_the_whole_drive_path_m"], r["heading_difference_deg"], r["ms_per_scan"]
        lines.append(f"| {r['bag']} | {r['scans']} | {r['path_length_m']} | {r['start_to_end_m']} | {r['valid_fixes']} of {r['second_half_scans']} ({100 * r['valid_share']:.1f} %) | "
                     f"{d['median']} / {d['rms']} / {d['max']} | {h['median']} / {h['max']} | {ms['median']} / {ms['95th_percentile']} / {ms['max']} | {r['scans_per_second_the_localiser_holds']} |")
    lines += ["", "| Bag | Points per scan | Under the floor: median / max share | Nearest return m: median / min | Circle with returns: median / min | Beyond 20 m: median / max share | Refused fixes, why |", "|---|---|---|---|---|---|---|"]
    for r in results:
        st = r["scan_stats"]
        lines.append(f"| {r['bag']} | {st['points_per_scan_median']} | {st['share_of_points_under_the_floor']['median']} / {st['share_of_points_under_the_floor']['max']} | "
                     f"{st['nearest_return_m_1st_percentile']['median']} / {st['nearest_return_m_1st_percentile']['min']} | "
                     f"{st['share_of_the_circle_with_returns']['median']} / {st['share_of_the_circle_with_returns']['min']} | "
                     f"{st['share_of_points_beyond_20_m']['median']} / {st['share_of_points_beyond_20_m']['max']} | {r['refused_because'] or 'none'} |")
    if a.gaps:
        lines += ["", "| Bag | " + " | ".join(f"Every {n}th scan: valid, lost for good after" for n in a.gaps) + " |", "|---|" + "---|" * len(a.gaps)]
        for r in results:
            lines.append(f"| {r['bag']} | " + " | ".join(
                f"{g['valid']} of {g['scans_given']} ({100 * g['valid_share']:.0f} %), {'never' if g['lost_for_good_after_scan'] is None else 'scan ' + str(g['lost_for_good_after_scan'])}"
                for g in r["with_scans_dropped"]) + " |")
    (out / f"report_{a.tag}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
