#!/usr/bin/env python3
"""Benchmark of the patrol's scan over many simulated sites: how fast, how complete, how safe.

    python tools/scan_bench.py out/scan_bench/scan                       # all sites below, --route scan
    python tools/scan_bench.py out/scan_bench/taught --route taught      # the same with the whole mapping drive
    python tools/scan_bench.py out/scan_bench/scan --sites H05 s1 --jobs 2
    python tools/scan_bench.py out/scan_bench/scan --table-only          # only rebuild bench.md

Every site runs tools/run_patrol.py --source sim (estimated pose, built map, YOLO). The mapping
drive of a site is recorded once into <out>/../teach/<site> and reused by every later benchmark,
so a comparison after a change does not drive it again. Writes <out>/<site>/ (the run) and
<out>/bench.md + bench.json: per site the scan time (the route, before any ladder is inspected),
the scan time per 100 m2 of mapped free floor, stops, ladders found / missed / duplicated, records
without a ladder, FALSE OK, contacts of the B2's outline and its least clearance.

Simulation results are not evidence for the real robot.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Every kind of site: the hall with its annex (default, s1..s5, 8-12 ladders), and from the hard
# set stools by a door, a two-sided stepladder, the standing types, distractors beside ladders,
# set-up faults, lying ladders, low light, people walking (their own walkers via --disturb).
SITES = ("default", "s1", "s2", "s3", "s4", "s5", "H04", "H05", "H09", "H12", "H13", "H14", "H17", "H18")
EXTRA = {"H18": ["--disturb", "people"]}
CLEARANCE_TARGET_M = 0.10          # CONFIRM


def run_one(site: str, out: Path, route: str, weights: str, detector: str) -> str:
    folder, teach = out / site, out.parent / "teach" / site
    cmd = [sys.executable, str(ROOT / "tools" / "run_patrol.py"), "--source", "sim", "--site", site, "--route", route,
           "--out", str(folder), "--teach", str(teach), "--detector", detector, "--weights", weights, "--no-pdf", "--no-rrd",
           *EXTRA.get(site, [])]
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "bench.log", "w", encoding="utf-8") as log:
        code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT,
                              env={**__import__("os").environ, "MUJOCO_GL": "cgl" if sys.platform == "darwin" else "egl"}).returncode
    return f"{site}: exit {code}"


def free_area_m2(folder: Path) -> float | None:
    """Mapped free floor of the site's map (its grid), m2."""
    try:
        import numpy as np
        g = np.load(folder.parent.parent / "teach" / folder.name / "map" / "grid.npz")
        cells = g["cells"]
        cell = float(g["cell_m"]) if "cell_m" in g else 0.1
        return float((cells == 1).sum()) * cell * cell
    except Exception:                                    # noqa: BLE001 (the table still shows the rest)
        return None


def row(folder: Path) -> dict | None:
    if not (folder / "run.json").is_file():
        return None
    r = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    e = json.loads((folder / "evaluation.json").read_text(encoding="utf-8")) if (folder / "evaluation.json").is_file() else {}
    t = e.get("summary", {}).get("totals", {})
    missed = [f"{l['ladder_id']} ({l['kind']}, {l['state']})" for s in e.get("sites", []) for l in s["ladders"] if not l["found"]]
    outline = r["collisions"]["body_outline"]
    area = free_area_m2(folder)
    return {"site": folder.name, "scan_s": r["route_seconds"], "total_s": r["seconds"], "area_m2": area,
            "scan_s_per_100m2": (100.0 * r["route_seconds"] / area) if area else None, "stops": len(r.get("scan_stops", [])),
            "waypoints": r["waypoints"], "ladders": t.get("ladders"), "found": t.get("found"), "missed": missed,
            "duplicates": t.get("duplicates"), "false_records": t.get("false_records"), "false_ok": t.get("false_ok"),
            "contacts": outline["contacts"], "least_clearance_m": outline["least_clearance_m"], "lost": r.get("lost") or "",
            "wall_s": r.get("wall_seconds")}


def table(out: Path) -> int:
    rows = [r for r in (row(f) for f in sorted(out.iterdir()) if f.is_dir()) if r]
    (out / "bench.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    fmt = lambda v, f: "-" if v is None else format(v, f)
    lines = ["# Scan benchmark (simulation; not evidence for the real robot)", "",
             "| Site | Scan s | s per 100 m2 | Stops | Found | Missed | Dup. | Records w/o ladder | FALSE OK | Contacts | Least clearance m | Total s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        least = fmt(r["least_clearance_m"], ".3f")
        if r["least_clearance_m"] is not None and r["least_clearance_m"] < CLEARANCE_TARGET_M:
            least = f"**{least}**"
        lines.append(f"| {r['site']} | {r['scan_s']:.0f} | {fmt(r['scan_s_per_100m2'], '.0f')} | {r['stops']} | {r['found']}/{r['ladders']} | "
                     f"{'; '.join(r['missed']) or '-'} | {r['duplicates']} | {r['false_records']} | {r['false_ok']} | {r['contacts']} | {least} | {r['total_s']:.0f} |")
    tot = lambda k: sum(r[k] or 0 for r in rows)
    lines += ["", f"All: {tot('found')}/{tot('ladders')} ladders found, {tot('duplicates')} duplicates, {tot('false_records')} records without a ladder, "
                  f"FALSE OK {tot('false_ok')}, contacts {tot('contacts')}, scan {tot('scan_s'):.0f} s in all."]
    (out / "bench.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if tot("false_ok") else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--sites", nargs="+", default=list(SITES))
    ap.add_argument("--route", choices=("scan", "taught"), default="scan")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--detector", choices=("yolo", "dino"), default="yolo")
    ap.add_argument("--weights", default=str(ROOT.parent / "yolov8m-oiv7.pt"))
    ap.add_argument("--table-only", action="store_true")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not a.table_only:
        with ThreadPoolExecutor(a.jobs) as pool:
            for msg in pool.map(lambda s: run_one(s, out, a.route, a.weights, a.detector), a.sites):
                print(msg, flush=True)
    return table(out)


if __name__ == "__main__":
    raise SystemExit(main())
