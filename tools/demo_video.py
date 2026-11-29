#!/usr/bin/env python3
"""A recorded walk as a video with the ladders drawn in, and the map with the path and the ladders.

    python tools/demo_video.py <extracted bag folder> --walkby <walk-by output folder> [--out <dir>] [--every 1]

    <out>/walk.mp4   every colour frame of the bag folder, people pixelated (ssp/privacy.py), and on the
                     frames where the walk-by had a ladder box: the box, "ladder <n>", the ladder's id
                     and its verdict, in the verdict's colour. A box is kept for two more frames so that
                     it does not flicker when the walk-by looked at every second frame.
    <out>/map.png    the map of the drive (<bag folder>/map, tools/build_map.py) with the driven path and
                     one ring per ladder, labelled the same way.

Needs <walk-by folder>/tracks.json (written by ssp/walkby.py since 29 Nov) and walkby.json. The boxes
are the ones the walk-by tracked; nothing is detected again here. The person detector runs on the GPU
(--no-pixelate skips it: such a video must not leave the laptop).

Fails when: the walk-by used other frames than the folder has (no boxes are drawn then); a person the
detector misses is not pixelated: look at the video before it is shown.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

COLOUR = {"OK": (60, 170, 40), "PLEASE_CHECK": (0, 150, 240), "NOT_OK": (40, 40, 220)}      # BGR
GREY = (160, 160, 160)
HOLD_FRAMES = 2


def label(img, text: str, at: tuple[int, int], colour) -> None:
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
    x, y = max(0, at[0]), max(h + 6, at[1])
    cv2.rectangle(img, (x, y - h - 6), (x + w + 6, y + 2), colour, -1)
    cv2.putText(img, text, (x + 3, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--walkby", required=True)
    ap.add_argument("--out")
    ap.add_argument("--every", type=int, default=1, help="use every Nth colour frame")
    ap.add_argument("--fps", type=float, default=0.0, help="default: from frames.csv")
    ap.add_argument("--no-pixelate", action="store_true")
    a = ap.parse_args()
    folder, walk = Path(a.folder), Path(a.walkby)
    out = Path(a.out) if a.out else walk / "demo"
    out.mkdir(parents=True, exist_ok=True)
    tracks = json.loads((walk / "tracks.json").read_text(encoding="utf-8"))
    by_frame: dict[str, list] = {}
    for t in tracks:
        for frame, *box in t["sightings"]:
            by_frame.setdefault(frame, []).append((t, box))
    frames = sorted((folder / "colour").glob("*.png"))[:: a.every]
    fps = a.fps
    if fps <= 0:
        try:
            stamps = [float(r["stamp"]) for r in csv.DictReader(open(folder / "frames.csv"))]
            fps = 1.0 / (float(np.median(np.diff(stamps))) * a.every)
        except Exception:
            fps = 10.0 / a.every
    anonymiser = None
    if not a.no_pixelate:
        from ssp.privacy import PersonDetector
        anonymiser = PersonDetector()

    raw = out / "walk_raw.mp4"
    writer, last, people_frames, boxed = None, {}, 0, 0
    for k, path in enumerate(frames):
        bgr = cv2.imread(str(path))
        here = by_frame.get(path.stem, [])
        for t, box in here:
            last[t["number"]] = (k, t, box)
        shown = [(t, box) for n, (at, t, box) in last.items() if k - at <= HOLD_FRAMES]
        if anonymiser is not None:
            rgb, seen = anonymiser.anonymise(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), keep=[tuple(b) for _, b in shown] or None)
            bgr, people_frames = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), people_frames + int(seen)
        for t, box in shown:
            colour = COLOUR.get(t.get("verdict"), GREY)
            x0, y0, x1, y1 = (int(v) for v in box)
            cv2.rectangle(bgr, (x0, y0), (x1, y1), colour, 3)
            label(bgr, f"ladder {t['number']}: {t.get('ladder_id') or '?'}  {t.get('verdict') or '?'}", (x0, y0 - 4), colour)
        boxed += bool(shown)
        if writer is None:
            writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), fps, (bgr.shape[1], bgr.shape[0]))
        writer.write(bgr)
    if writer is not None:
        writer.release()
    final = out / "walk.mp4"
    if shutil.which("ffmpeg") and raw.is_file():          # H.264: plays in a browser and in Telegram
        done = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26",
                               "-movflags", "+faststart", str(final)], capture_output=True, text=True)
        if done.returncode == 0:
            raw.unlink()
        else:
            raw.replace(final)
    elif raw.is_file():
        raw.replace(final)

    # The map with the path and the ladders.
    map_note = "no map folder: map.png not written"
    if (folder / "map" / "meta.json").is_file():
        from ssp.mapping import Map
        m = Map.load(folder / "map")
        scale = 6
        img = m.top_view(scale)
        g = m.grid
        px = lambda x, y: (int((x - g.origin[0]) / g.cell_m * scale), int(img.shape[0] - (y - g.origin[1]) / g.cell_m * scale))
        for t in tracks:
            colour = COLOUR.get(t.get("verdict"), GREY)
            c = px(*t["position_map"][:2])
            cv2.circle(img, c, 16, colour, 3)
            text = f"{t['number']}: {t.get('ladder_id') or '?'}  {t.get('verdict') or '?'}"
            width = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)[0][0] + 6
            left = c[0] + 20 if c[0] + 20 + width <= img.shape[1] else max(0, c[0] - 20 - width)     # kept inside the picture
            label(img, text, (left, c[1] + 6), colour)
        cv2.imwrite(str(out / "map.png"), img)
        map_note = f"map.png: {len(tracks)} ladder(s) on the map of {len(m.path)} poses"
    info = {"frames": len(frames), "fps": round(fps, 2), "frames_with_a_ladder_box": boxed, "frames_with_people_pixelated": people_frames,
            "pixelated": anonymiser is not None, "ladders": len(tracks), "video": str(final), "map": map_note}
    (out / "demo.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps(info, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
