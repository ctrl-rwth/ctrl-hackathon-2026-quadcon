#!/usr/bin/env python3
"""How wrong may the start pose be? Try many wrong start poses on the first scans of a drive.

    python tools/start_pose_sweep.py out/nav/default/drive2 --map out/nav/default/teach/map
    python tools/start_pose_sweep.py out/bag/<name> --map out/bag/<name>/map

The robot stands at the beginning of the drive. The localiser is started from the right pose
moved by a distance (in eight directions) and turned by an angle (both ways), and is given the
first scans. Reference: the pose it finds from the right start. No truth is needed.

Two tables, rows = turn error, columns = distance error:
  registration   in how many of the tries the registration ended within 5 cm and 1 deg of the
                 reference, with every limit switched off: the pull-in range of the method
  with limits    what ssp.localize.Limits makes of it: right / refused / WRONG BUT ACCEPTED

The cells of the tables are worked on side by side (--jobs), each process registering with one
thread. With all cores for every registration, as in normal use, the 741 tries take hours.
"""
from __future__ import annotations

import argparse
import math
import multiprocessing
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import localize, mapping  # noqa: E402
from ssp.motion import pose_difference, pose_from_2d  # noqa: E402

DISTANCES_M = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0)
TURNS_DEG = (0, 5, 10, 15, 20, 30, 45)
NEAR_M, NEAR_DEG = 0.05, 1.0
NO_LIMITS = localize.Limits(min_inlier_share=0.0, max_inlier_drop=1.0, max_mean_residual_m=9.0, search_jump_m=99.0, search_jump_deg=999.0, min_points=0)


def tries(distance: float, turn: float) -> list[tuple[float, float, float]]:
    """(dx, dy, dyaw) to try for one cell of the table."""
    directions = [math.radians(a) for a in range(0, 360, 45)] if distance > 0 else [0.0]
    signs = (1.0, -1.0) if turn > 0 else (1.0,)
    return [(distance * math.cos(a), distance * math.sin(a), s * math.radians(turn)) for a in directions for s in signs]


class Bench:
    """One map, the first scans of one drive, and the pose found from the right start."""

    def __init__(self, run_dir: str, map_dir: str, n_scans: int, threads: int = 0):
        self.built = mapping.Map.load(map_dir)
        self.run = mapping.Run.load(run_dir)
        self.scans = [s for _, s in zip(range(n_scans), self.run.scans())]
        self.matcher = localize.ScanMatcher(self.built.points, threads=threads)
        self.reference = self.final(self.built.start_pose, NO_LIMITS)

    def final(self, start: np.ndarray, limits: localize.Limits) -> localize.Fix:
        loc = localize.Localizer(self.matcher, start, self.run.imu, limits)
        for s in self.scans:
            fix = loc.update(s.xyz, s.t)
        return fix

    def cell(self, distance: float, turn: float) -> tuple[int, int, int, int, int]:
        """(tries, pulled in without limits, right, refused, wrong but accepted) for one cell."""
        near = lambda f: all(v <= lim for v, lim in zip(pose_difference(self.reference.pose, f.pose), (NEAR_M, NEAR_DEG)))
        pulled = right = refused = wrong = 0
        cases = tries(distance, turn)
        for dx, dy, dyaw in cases:
            start = self.built.start_pose @ pose_from_2d(dx, dy, dyaw)
            pulled += near(self.final(start, NO_LIMITS))
            judged = self.final(start, localize.Limits())
            right += judged.valid and near(judged)
            refused += not judged.valid
            wrong += judged.valid and not near(judged)
        return len(cases), pulled, right, refused, wrong


_bench: Bench | None = None


def _start_worker(run_dir: str, map_dir: str, n_scans: int) -> None:
    global _bench
    import cv2
    cv2.setNumThreads(1)
    _bench = Bench(run_dir, map_dir, n_scans, threads=1)


def _work(job: tuple[float, float]) -> tuple[float, float, tuple]:
    return job[0], job[1], _bench.cell(*job)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--map", required=True)
    ap.add_argument("--scans", type=int, default=5, help="standing scans given to the localiser")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2), help="processes working side by side")
    a = ap.parse_args()
    jobs = [(d, float(t)) for t in TURNS_DEG for d in DISTANCES_M]
    with multiprocessing.get_context("spawn").Pool(a.jobs, initializer=_start_worker, initargs=(a.run, a.map, a.scans)) as pool:
        done = {(d, t): counts for d, t, counts in pool.imap_unordered(_work, sorted(jobs, key=lambda j: -(j[0] + j[1] / 45.0)))}
    reference = Bench(a.run, a.map, a.scans).reference
    print(f"{a.run}: {a.scans} standing scans, map {a.map}; reference inlier share {reference.inlier_share:.2f}")
    head = "turn \\ distance  " + "".join(f"{d:>9.2f} m" for d in DISTANCES_M)
    tables = (("registration alone: pulled in / tries", lambda c: f"{c[1]}/{c[0]}"),
              ("with the limits: right / refused / WRONG BUT ACCEPTED", lambda c: f"{c[2]}/{c[3]}/{c[4]}"))
    for title, cell in tables:
        print(f"\n{title}\n{head}")
        for turn in TURNS_DEG:
            print(f"{turn:>6d} deg      " + "".join(f"{cell(done[(d, float(turn))]):>11s}" for d in DISTANCES_M))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
