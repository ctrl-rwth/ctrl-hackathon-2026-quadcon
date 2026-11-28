#!/usr/bin/env python3
"""Render a synthetic ladder dataset with instance masks from generated sites (YOLO-seg layout).

    python tools/render_dataset.py data/synth --train-seeds 10-29 --val-seeds 30-33 --per-site 70
    python tools/render_dataset.py data/synth_hard --train-seeds none --val-seeds none \
        --hard-train-seeds 100-119 --hard-val-seeds 120-123 --per-site 60

Generated sites (--train-seeds, --val-seeds): camera poses in front of ladders (0.6-6 m, up to
70 deg off the ladder's front) and random free poses looking anywhere (negatives).

Hard training rooms (--hard-*-seeds, sim/hardset.training_site): what the detector misses or
confuses on today's bags. Tritte, two-sided stepladders seen from the SIDE (up to 110 deg off
their front), platform ladders, leaning ladders with rungs or steps; and every distractor of
sim/distractors.py and building staircases as UNLABELLED negatives (the image has no label line
for them, so they teach "not a ladder").

Camera at the robot's height with the body sway, the real intrinsics and lens distortion,
exposure variation, pixel noise; wall and floor colours are randomised per site. One class:
ladder. Per image: labels/ (polygons, YOLO-seg) and labels_det/ (boxes, YOLO-detect). A mask is
the outline of the ladder's visible pixels with the gaps between the rungs closed (the label
format cannot hold holes); its box is the bounding box of the visible pixels.
manifest.json counts images and instances per class and the negatives per object class.

Seeds of the evaluation sites (default, s1..s5, the hard set: sim/hardset.EVAL_SEEDS) are
refused; train and val seeds must not overlap.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sim import distractors, generate, hardset  # noqa: E402
from sim import sensors as S  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

MIN_PIXELS = 900
SIDE_VIEW_DEG = 50.0          # a view more than this off the ladder's front counts as "from the side"


def seeds(spec: str) -> list[int]:
    if spec in ("", "none"):
        return []
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def check_seeds(train: list[int], val: list[int], hard_train: list[int], hard_val: list[int]) -> None:
    """Evaluation seeds are never rendered; a seed is in one split only."""
    forbidden = set(generate.PRESET_SEEDS.values()) | set(hardset.EVAL_SEEDS)
    used = set(train) | set(val) | set(hard_train) | set(hard_val)
    if used & forbidden:
        raise SystemExit(f"seeds {sorted(used & forbidden)} are evaluation seeds; do not train on them")
    if set(train) & set(val) or set(hard_train) & set(hard_val):
        raise SystemExit("a seed is in both train and val")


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


def box_of(labels: np.ndarray, index: int) -> tuple[int, int, int, int] | None:
    v, u = np.nonzero(labels == index)
    if len(u) < MIN_PIXELS:
        return None
    return int(u.min()), int(v.min()), int(u.max()) + 1, int(v.max()) + 1


def ladder_class(lad, off_front_deg: float | None = None) -> str:
    """Manifest class of a ladder instance: its checklist type, two-sided, seen from the side."""
    name = lad.checklist_type + ("_two_sided" if lad.two_sided else "") + ("_steps" if lad.ladder_type == "leaning" and lad.tread == "step" else "")
    if off_front_deg is not None and abs(off_front_deg) > SIDE_VIEW_DEG:
        name += "_side_view"
    return name


class Writer:
    def __init__(self, out: Path):
        self.out = out
        self.counts: dict[str, Counter] = {}

    def count(self, split: str, key: str, n: int = 1) -> None:
        self.counts.setdefault(split, Counter())[key] += n

    def write(self, robot: SimRobot, rng: np.random.Generator, split: str, name: str, x: float, y: float, yaw: float,
              target: str, off_front: dict[int, float]) -> None:
        """Render the view at body pose (x, y, yaw) and write image, polygons and boxes.
        off_front: ladder index -> how far off its front the camera looks (deg), for the classes."""
        robot._phase = rng.uniform(0, 6.28)
        robot.set_pose(x, y, yaw, stepping=float(rng.random() < 0.7))
        rgb = robot._to_colour_image(robot._render("d457_colour", *robot._colour_size()))
        rgb = S.finish_colour(rgb, robot.sensors, robot.rng, yaw_rate=float(rng.choice([0.0, 0.0, rng.uniform(-0.6, 0.6)])))
        labels = robot.ladder_labels()
        w, h = robot.sensors.colour.width, robot.sensors.colour.height
        seg, det = [], []
        for index in np.unique(labels[labels > 0]):
            polys = polygons(labels, int(index))
            box = box_of(labels, int(index))
            if not polys or box is None:
                continue
            seg.append("0 " + " ".join(f"{px / w:.5f} {py / h:.5f}" for px, py in polys[0]))
            x0, y0, x1, y1 = box
            det.append(f"0 {(x0 + x1) / 2 / w:.5f} {(y0 + y1) / 2 / h:.5f} {(x1 - x0) / w:.5f} {(y1 - y0) / h:.5f}")
            self.count(split, "instance:" + ladder_class(robot.site.ladders[int(index) - 1], off_front.get(int(index))))
        cv2.imwrite(str(self.out / "images" / split / f"{name}.jpg"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
        (self.out / "labels" / split / f"{name}.txt").write_text("\n".join(seg), encoding="utf-8")
        (self.out / "labels_det" / split / f"{name}.txt").write_text("\n".join(det), encoding="utf-8")
        self.count(split, "images")
        self.count(split, "instances", len(seg))
        if not seg:
            self.count(split, "negative_images")
            self.count(split, "negative:" + target)


def _randomise_look(robot: SimRobot, rng: np.random.Generator) -> None:
    m = robot.model
    for name, lo, hi in (("wall", 0.5, 0.85), ("floor", 0.6, 1.0), ("plasterboard", 0.7, 0.95)):
        g = rng.uniform(lo, hi)
        m.mat_rgba[m.material(name).id][:3] = np.clip(g + rng.uniform(-0.06, 0.06, 3), 0, 1)
    m.vis.headlight.ambient[:] = rng.uniform(0.3, 0.55)
    m.vis.headlight.diffuse[:] = rng.uniform(0.15, 0.4)


def _off_front(site, x: float, y: float) -> dict[int, float]:
    """For every ladder: the angle between its front direction and the direction to the camera."""
    out = {}
    for k, lad in enumerate(site.ladders, start=1):
        cx, cy = lad.footprint()[0]
        a = math.degrees(math.atan2(y - cy, x - cx)) - lad.aisle_yaw_deg
        out[k] = (a + 180.0) % 360.0 - 180.0
    return out


def render_site(seed: int, writer: Writer, split: str, per_site: int, rng: np.random.Generator) -> None:
    site = generate.generate_site(seed)
    robot = SimRobot(site=site, seed=seed, build_dir=writer.out / "build")
    _randomise_look(robot, rng)
    for k in range(per_site):
        for _ in range(30):                                # find a pose that is free
            if rng.random() < 0.75:
                lad = site.ladders[int(rng.integers(len(site.ladders)))]
                cx, cy = lad.footprint()[0]
                a = math.radians(lad.aisle_yaw_deg) + rng.uniform(-1.2, 1.2)
                d = rng.uniform(0.6, 6.0) + robot.camera_offset
                x, y = cx + d * math.cos(a), cy + d * math.sin(a)
                yaw = a + math.pi + rng.uniform(-0.35, 0.35)
                target = "ladder"
            else:
                x0, y0, x1, y1 = site.bounds
                x, y, yaw = rng.uniform(x0 + 0.6, x1 - 0.6), rng.uniform(y0 + 0.6, y1 - 0.6), rng.uniform(-math.pi, math.pi)
                target = "random"
            if not robot.collides(x, y):
                break
        else:
            continue
        writer.write(robot, rng, split, f"s{seed:03d}_{k:04d}", x, y, yaw, target, _off_front(site, x, y))
    robot.close()


def render_hard_site(seed: int, writer: Writer, split: str, per_site: int, rng: np.random.Generator) -> None:
    site = hardset.training_site(seed)
    robot = SimRobot(site=site, seed=seed, build_dir=writer.out / "build")
    _randomise_look(robot, rng)
    for k in range(per_site):
        for _ in range(30):
            r = rng.random()
            if r < 0.6:                                    # a ladder, often from the side
                lad = site.ladders[int(rng.integers(len(site.ladders)))]
                (cx, cy), front, spread = lad.footprint()[0], lad.aisle_yaw_deg, (110.0 if lad.ladder_type == "step" else 60.0)
                target = "ladder"
            elif r < 0.9:                                  # a distractor or the staircase: a negative unless a ladder is in view too
                thing = site.distractors[int(rng.integers(len(site.distractors)))]
                (cx, cy), front, spread = thing.center, thing.yaw_deg - (90.0 if thing.kind in distractors.LENGTH_ALONG_X else 0.0), 70.0
                target = thing.kind
            else:
                x0, y0, x1, y1 = site.bounds
                cx, cy, front, spread, target = rng.uniform(x0 + 1, x1 - 1), rng.uniform(y0 + 1, y1 - 1), rng.uniform(-180, 180), 180.0, "random"
            a = math.radians(front + rng.uniform(-spread, spread))
            d = rng.uniform(1.0, 5.0) + robot.camera_offset
            x, y = cx + d * math.cos(a), cy + d * math.sin(a)
            yaw = a + math.pi + rng.uniform(-0.3, 0.3)
            x0, y0, x1, y1 = site.bounds
            if x0 + 0.5 < x < x1 - 0.5 and y0 + 0.5 < y < y1 - 0.5 and not robot.collides(x, y):
                break
        else:
            continue
        writer.write(robot, rng, split, f"h{seed:03d}_{k:04d}", x, y, yaw, target, _off_front(site, x, y))
    robot.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--train-seeds", default="10-29")
    ap.add_argument("--val-seeds", default="30-33")
    ap.add_argument("--hard-train-seeds", default="none", help="hard training rooms (sim/hardset.training_site), e.g. 100-119")
    ap.add_argument("--hard-val-seeds", default="none", help="e.g. 120-123")
    ap.add_argument("--per-site", type=int, default=70)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    plan = {"train": (seeds(a.train_seeds), seeds(a.hard_train_seeds)), "val": (seeds(a.val_seeds), seeds(a.hard_val_seeds))}
    check_seeds(plan["train"][0], plan["val"][0], plan["train"][1], plan["val"][1])
    rng = np.random.default_rng(1234)
    writer = Writer(out)
    for split, (plain, hard) in plan.items():
        for sub in ("images", "labels", "labels_det"):
            (out / sub / split).mkdir(parents=True, exist_ok=True)
        for seed in plain:
            render_site(seed, writer, split, a.per_site, rng)
        for seed in hard:
            render_hard_site(seed, writer, split, a.per_site, rng)
        c = writer.counts.get(split, Counter())
        print(f"{split}: {c['images']} images, {c['instances']} ladder instances, {c['negative_images']} without a ladder")
    (out / "data.yaml").write_text(f"path: {out}\ntrain: images/train\nval: images/val\nnames:\n  0: ladder\n", encoding="utf-8")
    manifest = {"seeds": {"train": plan["train"][0], "val": plan["val"][0], "hard_train": plan["train"][1], "hard_val": plan["val"][1]},
                "evaluation_seeds_refused": sorted(set(generate.PRESET_SEEDS.values()) | set(hardset.EVAL_SEEDS)),
                "per_site": a.per_site, "classes": {"0": "ladder"},
                "labels": {"labels": "YOLO-seg polygons", "labels_det": "YOLO-detect boxes"},
                "counts": {split: dict(sorted(c.items())) for split, c in writer.counts.items()}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(out / "manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
