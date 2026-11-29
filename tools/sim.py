#!/usr/bin/env python3
"""The simulation in one command. Picks the Python that has what a step needs, mjpython for
windows on a Mac, the YOLO weights and the graphics backend, and opens the results.

    python tools/sim.py sites                      what sites there are
    python tools/sim.py view   [SITE]              contact sheet of a site: every ladder, its truth, a top view
    python tools/sim.py drive  [SITE]              drive the robot yourself (arrows, ENTER stop, - / = zoom)
    python tools/sim.py patrol [SITE] [--watch]    the robot maps, scans and inspects by itself; --watch: live in Rerun
    python tools/sim.py bench  [SITE ...]          scan time, ladders found, contacts, FALSE OK (tools/scan_bench.py)
    python tools/sim.py test                       the unit tests

SITE defaults to "construction" (sim/construction.py). Others: default, s1..s5, H04..H18, REG01..03.
Results go to out/; the command says where. Simulation results are not evidence for the real robot.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEEDS = {"view": ("mujoco", "cv2"), "drive": ("mujoco", "cv2"), "patrol": ("mujoco", "cv2", "ultralytics", "kiss_icp"),
         "bench": ("mujoco", "cv2", "ultralytics", "kiss_icp"), "test": ("pytest", "mujoco")}
INSTALL = {"ultralytics": "ultralytics", "kiss_icp": "kiss-icp==1.3.0", "mujoco": "mujoco", "cv2": "opencv-python-headless",
           "pytest": "pytest", "rerun": "rerun-sdk"}
SITES = {
    "construction": "the realistic shell: 18 ladders (every kind, state and set-up fault), 18 distractors, 2 workers",
    "default": "the hand-made mock course: hall + corridor + 2 rooms, 8 ladders, one per state of the brief",
    "s1..s5": "generated sites, 12 ladders each, every type, material, label state and defect across the five",
    "H04..H18": "hard set: one failure of the real bags per site (sim/hardset.py), e.g. H05 two-sided stepladder",
    "REG01..03": "copies of default, s1, s2 for regression",
}


def pythons() -> list[Path]:
    """This interpreter first, then the repo's venv, then a venv one folder up."""
    out = [Path(sys.executable)]
    for p in (ROOT / ".venv" / "bin" / "python", ROOT.parent / ".venv" / "bin" / "python"):
        if p.is_file() and p not in out:
            out.append(p)
    return out


def has(python: Path, modules: tuple[str, ...]) -> list[str]:
    """The modules this Python lacks."""
    code = "import importlib.util as u,sys;print(','.join(m for m in sys.argv[1:] if u.find_spec(m) is None))"
    res = subprocess.run([str(python), "-c", code, *modules], capture_output=True, text=True)
    return [m for m in res.stdout.strip().split(",") if m]


def pick(step: str) -> Path:
    best, missing_best = None, None
    for p in pythons():
        missing = has(p, NEEDS[step])
        if not missing:
            return p
        if missing_best is None or len(missing) < len(missing_best):
            best, missing_best = p, missing
    pkgs = " ".join(INSTALL.get(m, m) for m in missing_best)
    raise SystemExit(f"'{step}' needs {', '.join(missing_best)}. Install it into a venv, for example:\n"
                     f"    {best.parent / 'pip'} install {pkgs}")


def weights() -> str:
    for p in (ROOT / "yolov8m-oiv7.pt", ROOT.parent / "yolov8m-oiv7.pt"):
        if p.is_file():
            return str(p)
    return "yolov8m-oiv7.pt"            # Ultralytics downloads it on first use


def env() -> dict:
    return {**os.environ, "MUJOCO_GL": os.environ.get("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl"),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}


def run(cmd: list, **kw) -> int:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], cwd=ROOT, env=env(), **kw).returncode


def show(*paths: Path) -> None:
    for p in paths:
        if p.exists():
            print("->", p)
            opener = "open" if sys.platform == "darwin" else shutil.which("xdg-open")
            if opener and os.environ.get("SSP_NO_OPEN") is None:
                subprocess.run([opener, str(p)], check=False)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("step", choices=("sites", "view", "drive", "patrol", "bench", "test"))
    ap.add_argument("sites", nargs="*", default=[])
    ap.add_argument("--watch", action="store_true", help="patrol: watch it live in Rerun")
    ap.add_argument("--route", choices=("scan", "taught"), default="scan", help="patrol: scan (a few stops) or taught (the whole mapping drive)")
    a = ap.parse_args()
    site = a.sites[0] if a.sites else "construction"
    if a.step == "sites":
        for name, what in SITES.items():
            print(f"  {name:13s} {what}")
        return 0
    if a.step == "test":                   # with kiss_icp if there is one: else the mission tests are skipped
        full = next((p for p in pythons() if not has(p, ("pytest", "mujoco", "kiss_icp"))), None)
        py = full or pick("test")
        if full is None:
            print("note: no Python with kiss-icp found, tests/test_mission.py will be skipped")
    else:
        py = pick(a.step)
    if a.step == "view":
        out = ROOT / "out" / "sim" / "gallery"
        code = run([py, "tools/sim_gallery.py", out, *(a.sites or [site])])
        show(*(out / f"site_{s}.jpg" for s in (a.sites or [site])))
        return code
    if a.step == "drive":
        mj = py.with_name("mjpython")
        exe = mj if sys.platform == "darwin" and mj.is_file() else py
        print("Click into the 3D view. Arrows: faster / slower / turn (each press adds a step). ENTER: stop. - / =: zoom.")
        return run([exe, "tools/sim_teleop.py", "--site", site])
    if a.step == "patrol":
        out = ROOT / "out" / "patrol" / site
        cmd = [py, "tools/run_patrol.py", "--source", "sim", "--site", site, "--out", out, "--route", a.route,
               "--detector", "yolo", "--weights", weights(), "--no-pdf"]
        print(f"First a mapping drive, then the map, then the patrol on its own. This takes minutes; results in {out}.")
        code = run(cmd + (["--view"] if a.watch else []))
        show(out / "top_view.png", out / "evaluation.md")
        return code
    if a.step == "bench":
        out = ROOT / "out" / "scan_bench" / "latest"
        code = run([py, "tools/scan_bench.py", out, "--sites", *(a.sites or [site]), "--weights", weights()])
        show(out / "bench.md")
        return code
    return run([py, "-m", "pytest", "-q", "tests"])


if __name__ == "__main__":
    raise SystemExit(main())
