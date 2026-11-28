#!/usr/bin/env python3
"""Render a synthetic ladder dataset with instance masks from generated sites (YOLO-seg layout).

    python tools/render_dataset.py data/synth --train-seeds 10-29 --val-seeds 30-33 --per-site 70

For every site: camera poses in front of ladders (0.6-6 m, up to 70 deg off the ladder's
front) and random free poses looking anywhere (negatives). Camera at the robot's height with
the body sway, the real intrinsics and lens distortion, exposure variation, pixel noise;
wall and floor colours are randomised per site. One class: ladder. A mask is the outline of
the ladder's visible pixels with the gaps between the rungs closed (the label format cannot
hold holes).

Sites used for the pipeline evaluation (default, s1..s5 = seeds 1..5) must not be rendered here.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

MIN_PIXELS = 900


def seeds(spec: str) -> list[int]:
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def polygons(labels: np.ndarray, index: int) -> list[np.ndarray]:
    """Outline(s) of one ladder's visible pixels, gaps between rungs closed."""
    mask = (labels == index).astype(np.uint8)
    if int(mask.sum()) < MIN_PIXELS:
        return []
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours:
        if cv2.contourArea(c) < MIN_PIXELS:
            continue
        c = cv2.approxPolyDP(c, 2.0, True).reshape(-1, 2)
        if len(c) >= 3:
            out.append(c)
    return out[:1] if out else []                          # one polygon per instance: the largest comes first


def render_site(seed: int, out: Path, split: str, per_site: int, rng: np.random.Generator) -> tuple[int, int]:
    site = generate.generate_site(seed)
    robot = SimRobot(site=site, seed=seed, build_dir=out / "build")
    m = robot.model
    for name, lo, hi in (("wall", 0.5, 0.85), ("floor", 0.6, 1.0), ("plasterboard", 0.7, 0.95)):
        g = rng.uniform(lo, hi)
        m.mat_rgba[m.material(name).id][:3] = np.clip(g + rng.uniform(-0.06, 0.06, 3), 0, 1)
    m.vis.headlight.ambient[:] = rng.uniform(0.3, 0.55)
    m.vis.headlight.diffuse[:] = rng.uniform(0.15, 0.4)
    w, h = robot.sensors.colour.width, robot.sensors.colour.height
    images = instances = 0
    for k in range(per_site):
        for _ in range(30):                                # find a pose that is free
            if rng.random() < 0.75:
                lad = site.ladders[int(rng.integers(len(site.ladders)))]
                cx, cy = lad.footprint()[0]
                a = math.radians(lad.aisle_yaw_deg) + rng.uniform(-1.2, 1.2)
                d = rng.uniform(0.6, 6.0) + robot.camera_offset
                x, y = cx + d * math.cos(a), cy + d * math.sin(a)
                yaw = a + math.pi + rng.uniform(-0.35, 0.35)
            else:
                x0, y0, x1, y1 = site.bounds
                x, y, yaw = rng.uniform(x0 + 0.6, x1 - 0.6), rng.uniform(y0 + 0.6, y1 - 0.6), rng.uniform(-math.pi, math.pi)
            if not robot.collides(x, y):
                break
        else:
            continue
        robot._phase = rng.uniform(0, 6.28)
        robot.set_pose(x, y, yaw, stepping=float(rng.random() < 0.7))
        rgb = robot._to_colour_image(robot._render("d457_colour", *robot._colour_size()))
        rgb = S.finish_colour(rgb, robot.sensors, robot.rng, yaw_rate=float(rng.choice([0.0, 0.0, rng.uniform(-0.6, 0.6)])))
        labels = robot.ladder_labels()
        lines = []
        for index in np.unique(labels[labels > 0]):
            for poly in polygons(labels, int(index)):
                lines.append("0 " + " ".join(f"{px / w:.5f} {py / h:.5f}" for px, py in poly))
        name = f"s{seed:03d}_{k:04d}"
        cv2.imwrite(str(out / "images" / split / f"{name}.jpg"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
        (out / "labels" / split / f"{name}.txt").write_text("\n".join(lines), encoding="utf-8")
        images += 1
        instances += len(lines)
    robot.close()
    return images, instances


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--train-seeds", default="10-29")
    ap.add_argument("--val-seeds", default="30-33")
    ap.add_argument("--per-site", type=int, default=70)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    used = set(seeds(a.train_seeds)) | set(seeds(a.val_seeds))
    if used & set(generate.PRESET_SEEDS.values()):
        raise SystemExit("seeds 1-5 are the evaluation sites; do not train on them")
    rng = np.random.default_rng(1234)
    for split, spec in (("train", a.train_seeds), ("val", a.val_seeds)):
        for sub in ("images", "labels"):
            (out / sub / split).mkdir(parents=True, exist_ok=True)
        total = [0, 0]
        for seed in seeds(spec):
            n, k = render_site(seed, out, split, a.per_site, rng)
            total[0] += n
            total[1] += k
        print(f"{split}: {total[0]} images, {total[1]} ladder instances")
    (out / "data.yaml").write_text(f"path: {out}\ntrain: images/train\nval: images/val\nnames:\n  0: ladder\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
