#!/usr/bin/env python3
"""Fine-tune the ladder detector on real and synthetic pictures, keeping the pretrained "Ladder" output.

    python tools/train_detector.py data/ladder_mix --real data/openimages --synth data/synth --parts real,synth --name mix

Real pictures: Open Images V7 images that carry a "Ladder" box (see docs/DATA_SOURCES.md for how
to fetch them). Synthetic pictures: tools/render_dataset.py.

The folder that is built:
    images/train        real train + synthetic train
    images/val          real "validation" + the first two synthetic validation sites (picks the epoch)
    images/test_real    real "test": never trained on, never used to pick anything
    images/test_synth   the other synthetic validation sites
    labels/...          one "<class> cx cy w h" line per box, class = index of "Ladder" in the base model
    <name>.yaml, train_<name>.txt

The base model has 601 classes. The data file names all of them and only "Ladder" is labelled,
so the detection head is not replaced: training continues from a head that already knows
ladders. The other 600 outputs are pushed towards "nothing here", which is fine because the
weights that come out are only good for ladders (the people blur must keep the base weights).

Not in git: pictures, labels, weights, runs.
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SYNTH_VAL_SITES = 2          # synthetic validation sites that go to images/val; the rest are test_synth


def _write(folder: Path, split: str, name: str, image: Path, lines: list[str]) -> Path:
    target = folder / "images" / split / f"{name}.jpg"
    if not target.exists():
        shutil.copy2(image, target)
    (folder / "labels" / split / f"{name}.txt").write_text("\n".join(lines), encoding="utf-8")
    return target


def add_real(folder: Path, real: Path, cls: int) -> dict[str, list[Path]]:
    """Open Images rows (XMin, XMax, YMin, YMax as fractions of the picture) -> YOLO lines."""
    out: dict[str, list[Path]] = defaultdict(list)
    for oi_split, split in (("train", "train"), ("validation", "val"), ("test", "test_real")):
        boxes: dict[str, list[str]] = defaultdict(list)
        with open(real / f"{oi_split}-ladder.csv", newline="", encoding="utf-8") as f:
            for row in csv.reader(f):
                x0, x1, y0, y1 = (float(v) for v in row[4:8])
                boxes[row[0]].append(f"{cls} {(x0 + x1) / 2:.6f} {(y0 + y1) / 2:.6f} {x1 - x0:.6f} {y1 - y0:.6f}")
        for image_id, lines in sorted(boxes.items()):
            image = real / "images" / oi_split / f"{image_id}.jpg"
            if image.is_file():
                out[split].append(_write(folder, split, f"oi_{image_id}", image, lines))
    return out


def add_synth(folder: Path, synth: Path, cls: int) -> dict[str, list[Path]]:
    """Outlines from tools/render_dataset.py -> the box around each outline."""
    out: dict[str, list[Path]] = defaultdict(list)
    val_sites = sorted({p.name.split("_")[0] for p in (synth / "images" / "val").glob("*.jpg")})
    for src_split in ("train", "val"):
        for image in sorted((synth / "images" / src_split).glob("*.jpg")):
            site = image.name.split("_")[0]
            split = "train" if src_split == "train" else ("val" if site in val_sites[:SYNTH_VAL_SITES] else "test_synth")
            lines = []
            for line in (synth / "labels" / src_split / f"{image.stem}.txt").read_text(encoding="utf-8").splitlines():
                v = [float(x) for x in line.split()[1:]]
                xs, ys = v[0::2], v[1::2]
                x0, x1, y0, y1 = max(0.0, min(xs)), min(1.0, max(xs)), max(0.0, min(ys)), min(1.0, max(ys))
                lines.append(f"{cls} {(x0 + x1) / 2:.6f} {(y0 + y1) / 2:.6f} {x1 - x0:.6f} {y1 - y0:.6f}")
            out[split].append(_write(folder, split, f"synth_{image.stem}", image, lines))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--real", default="data/openimages")
    ap.add_argument("--synth", default="data/synth")
    ap.add_argument("--parts", default="real,synth", help="what to train on: real, synth or real,synth")
    ap.add_argument("--name", default="mix")
    ap.add_argument("--base", default="yolov8m-oiv7.pt")
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=1e-4, help="AdamW start rate; small, the model is already trained. CONFIRM")
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()

    from ultralytics import YOLO
    model = YOLO(a.base)
    names = model.names
    cls = next(i for i, n in names.items() if n.lower() == "ladder")
    folder = Path(a.folder).resolve()
    for split in ("train", "val", "test_real", "test_synth"):
        for sub in ("images", "labels"):
            (folder / sub / split).mkdir(parents=True, exist_ok=True)
    real, synth = add_real(folder, Path(a.real), cls), add_synth(folder, Path(a.synth), cls)
    parts = set(a.parts.split(","))
    train = (real["train"] if "real" in parts else []) + (synth["train"] if "synth" in parts else [])
    (folder / f"train_{a.name}.txt").write_text("\n".join(str(p) for p in train), encoding="utf-8")
    yaml = folder / f"{a.name}.yaml"
    yaml.write_text(f"path: {folder}\ntrain: train_{a.name}.txt\nval: images/val\ntest: images/test_real\nnames:\n"
                    + "".join(f"  {i}: {n!r}\n" for i, n in names.items()), encoding="utf-8")
    print(f"real: {({k: len(v) for k, v in real.items()})}  synthetic: {({k: len(v) for k, v in synth.items()})}")
    print(f"{a.name}: training on {len(train)} pictures ({a.parts}); class {cls} = {names[cls]}")
    if a.build_only:
        return 0
    model.train(data=str(yaml), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, optimizer="AdamW", lr0=a.lr, lrf=0.1,
                cos_lr=True, warmup_epochs=1, close_mosaic=5, seed=0, workers=8, plots=False,
                project=str(ROOT / "runs" / "ladder"), name=a.name, exist_ok=True)
    print(f"weights: {ROOT / 'runs' / 'ladder' / a.name / 'weights' / 'best.pt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
