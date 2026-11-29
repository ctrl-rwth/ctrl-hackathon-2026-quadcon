#!/usr/bin/env python3
"""Does the Grounding DINO detector (ssp/detector.py: "ladder ." with a "staircase ." veto) find
the ladders and leave the building's staircase alone, and how long does a frame take?

    python tools/dino_table.py <frames folder> --out out/dino_table

The frames are 24 pictures from three recordings (every 90th frame of conferenceRoomNew,
ladderWithSticker and stairs). What is in them was judged by eye (Ogi, 28 Nov 2026), per frame,
not per box. So "found" means: at least one box in the frame was kept as a ladder. Whether that
box lies on the ladder is not checked; dino_frames.json has every candidate with its two scores.

The detector is called as the patrol calls it, once per frame. The time is that call's, after
one call to warm the GPU up; the pictures are read from disk before the clock starts."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import detector as D  # noqa: E402

LADDER = {"conferenceRoomNew_000000", "conferenceRoomNew_000180", "conferenceRoomNew_000450", "conferenceRoomNew_000540",
          "conferenceRoomNew_000630", "conferenceRoomNew_000720", "conferenceRoomNew_000810",
          "ladderWithSticker_000003", "ladderWithSticker_000183", "ladderWithSticker_000363", "ladderWithSticker_000453"}
STAIRCASE = {"stairs_000270", "stairs_000360", "stairs_000450"}          # the building's staircase: not a ladder


def fate(candidate: dict, size=None) -> str:
    """Ladder or staircase by the rule as it is now, from the two stored scores: the stored
    boxes of a run stay usable when the rule for the veto changes."""
    if candidate["fate"] == "merged into a better box":
        return candidate["fate"]
    return "staircase" if D.is_staircase(candidate["ladder"], candidate["staircase"], box=candidate["box"], size=size) else "ladder"


def table(frames: dict[str, dict]) -> dict:
    row = {"found": [], "missed": [], "staircase_frames": [], "other_false_boxes": 0, "other_false_frames": [], "ladder_boxes_in_ladder_frames": 0}
    for name, f in sorted(frames.items()):
        n = sum(1 for c in f["candidates"] if fate(c, f["size"]) == "ladder")
        if name in LADDER:
            row["found" if n else "missed"].append(name)
            row["ladder_boxes_in_ladder_frames"] += n
        elif name in STAIRCASE:
            if n:
                row["staircase_frames"].append(name)
        elif n:
            row["other_false_boxes"] += n
            row["other_false_frames"].append(name)
    seconds = [f["seconds"] for f in frames.values()]
    two = [f["seconds"] for f in frames.values() if f["passes"] == 2]
    one = [f["seconds"] for f in frames.values() if f["passes"] == 1]
    row["seconds_per_frame"] = round(sum(seconds) / len(seconds), 3)
    row["seconds_one_pass"] = round(sum(one) / len(one), 3) if one else None
    row["seconds_two_passes"] = round(sum(two) / len(two), 3) if two else None
    row["frames_with_two_passes"] = len(two)
    row["dropped_as_staircase"] = sum(1 for f in frames.values() for c in f["candidates"] if fate(c, f["size"]) == "staircase")
    return row


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("frames")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    store = out / "dino_frames.json"
    if store.is_file() and store.stat().st_size:            # an empty file is what a crash leaves behind
        frames = json.loads(store.read_text(encoding="utf-8"))
    else:
        import cv2
        det = D.DinoLadderDetector()
        images = {p.stem: cv2.cvtColor(cv2.imread(str(p)), cv2.COLOR_BGR2RGB) for p in sorted(Path(a.frames).glob("*.png"))}
        det.detect(next(iter(images.values())))             # warm-up, not timed
        frames = {}
        for name, rgb in images.items():
            passes, t0 = det.passes, time.perf_counter()
            det.detect(rgb)
            if det.device == "cuda":
                det.torch.cuda.synchronize()
            frames[name] = {"seconds": round(time.perf_counter() - t0, 4), "passes": det.passes - passes, "size": list(rgb.shape[:2]), "candidates": det.last}
        with open(store, "w", encoding="utf-8") as f:       # on disk before anything else happens
            json.dump({"detector": det.name, "frames": frames}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        frames = {"detector": det.name, "frames": frames}
    unknown = (LADDER | STAIRCASE) - set(frames["frames"])
    if unknown:
        print(f"frames named in the ground truth but not in the folder: {sorted(unknown)}")
        return 1
    r = table(frames["frames"])
    others = len(frames["frames"]) - len(LADDER) - len(STAIRCASE)
    text = "\n".join([
        frames["detector"] + f" | table computed with DINO_VETO_MARGIN {D.DINO_VETO_MARGIN}, no veto within {D.DINO_BORDER_PX} px of the border", "",
        f"| ladder frames found /{len(LADDER)} | staircase frames with a ladder box /{len(STAIRCASE)} | false boxes in the {others} other frames | ladder boxes in the ladder frames | candidates dropped as staircase | s per frame | one pass | two passes ({r['frames_with_two_passes']} frames) |",
        "|---|---|---|---|---|---|---|---|",
        f"| {len(r['found'])} | {len(r['staircase_frames'])} | {r['other_false_boxes']} | {r['ladder_boxes_in_ladder_frames']} | {r['dropped_as_staircase']} | {r['seconds_per_frame']} | {r['seconds_one_pass']} | {r['seconds_two_passes']} |",
        "", f"missed: {r['missed'] or '-'}", f"staircase taken for a ladder in: {r['staircase_frames'] or '-'}", f"false boxes in: {r['other_false_frames'] or '-'}"])
    for name in (out / "dino_table.md", out / "dino_table.json"):
        with open(name, "w", encoding="utf-8") as f:
            f.write(text + "\n" if name.suffix == ".md" else json.dumps(r, indent=1))
            f.flush()
            os.fsync(f.fileno())
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
