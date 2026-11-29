#!/usr/bin/env python3
"""Walk past ladders on real robot data: one record per ladder, the team's detector and
checker, the team's German PDF, and a Telegram message per ladder.

    python tools/walk_by.py --folder out/bag/<name> --out out/walkby/<name>                 # dry run: no paid call, no Telegram
    python tools/walk_by.py --folder out/bag/<name> --out out/walkby/<name> --paid --send   # costs money, sends messages

--folder is an extracted bag (tools/extract_frames.py) with poses (tools/run_odometry.py).
What happens per ladder, and what leaves the laptop: ssp/walkby.py.

    --paid   the team's checker is called: at most once per ladder and 8 times per run (OPENAI_API_KEY)
    --send   the Java protocol sends every ladder to Telegram (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
Without them nothing is sent anywhere; the PDFs are still written (the protocol runs locally).

Writes into --out: ladder_<n>/ (photos/, pdf/, protocol.csv, results.json, walkby.json) per
ladder, walkby.json (all ladders), tracks.json, run.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import maptype, walkby  # noqa: E402
from ssp.interfaces import CameraMount, FolderSource  # noqa: E402
from ssp.java_protocol import JavaProtocolError, find_jar  # noqa: E402
from ssp.patrol import Patrol  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--folder", required=True, help="extracted bag with odometry/trajectory.csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", help="inspection date YYYY-MM-DD (default: today)")
    ap.add_argument("--every", type=int, default=1, help="use every Nth extracted frame")
    ap.add_argument("--paid", action="store_true", help=f"call the team's checker (OpenAI): once per ladder, {walkby.CHECKER_CALLS_PER_RUN} per run at most")
    ap.add_argument("--send", action="store_true", help="send every ladder to Telegram")
    ap.add_argument("--label-runs", type=int, default=walkby.LABEL_RUNS, help="VLM runs per label read, 1 to 3 (each costs)")
    ap.add_argument("--report-when-passed", action="store_true",
                    help="finish a ladder 3 s after the robot left it, as a live walk has to (default for a recorded tour: "
                         "every ladder is finished at the end, with everything the tour showed of it)")
    ap.add_argument("--replay-boxes", help="dino_boxes.csv of an earlier run on the same frames: its ladder boxes are used again "
                                           "and no model runs (no GPU). Dry runs only; people are NOT pixelated in such a run")
    ap.add_argument("--camera-ahead-of-lidar", type=float, default=0.08, help="metres, tape measure. CONFIRM")
    ap.add_argument("--camera-left-of-lidar", type=float, default=-0.012, help="metres. CONFIRM")
    a = ap.parse_args()
    missing = ([v for v in ("OPENAI_API_KEY",) if a.paid and not os.environ.get(v)]
               + [v for v in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if a.send and not os.environ.get(v)])
    if missing:
        print(f"REFUSED: {', '.join(missing)} not set in this shell. Nothing was run.", file=sys.stderr)
        return 2
    try:
        find_jar()
    except JavaProtocolError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    programs = {}
    if a.replay_boxes:
        if a.paid or a.send:
            print("REFUSED: --replay-boxes pixelates nobody, so it cannot be combined with --paid or --send.", file=sys.stderr)
            return 2
        from ssp.detector import ReplayDetector
        detector = ReplayDetector(a.replay_boxes)
        patrol = Patrol(detector, out, min_sightings=2, anonymiser=None)
        programs["team_detector"] = lambda image: []          # the team's detector is a model too: our box is used for the crop
    else:
        from ssp.detector import DinoLadderDetector
        from ssp.privacy import PersonDetector
        detector = DinoLadderDetector(log=out / "dino_boxes.csv", veto_dir=out / "vetoed")
        patrol = Patrol(detector, out, min_sightings=2, anonymiser=PersonDetector())
    patrol.map_points = maptype.scan_map(a.folder)
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    walk = walkby.WalkBy(patrol, today, site=Path(a.folder).name, paid=a.paid, send=a.send, label_runs=a.label_runs, report_at_end=not a.report_when_passed, **programs)
    print(f"{'PAID' if a.paid else 'DRY RUN (no paid call)'}, {'Telegram ON' if a.send else 'no Telegram'}; "
          f"LiDAR map: {'none' if patrol.map_points is None else len(patrol.map_points)} cells", flush=True)
    frames = 0
    for obs in FolderSource(a.folder, CameraMount(a.camera_ahead_of_lidar, a.camera_left_of_lidar), every=a.every).frames():
        detector.frame = obs.name
        walk.observe(obs)
        frames += 1
    ladders = walk.finish()
    not_records = [{"track": f.track_id, "why": f.result.get("why")} for f in walk.files.values() if f.result.get("record") is False]
    info = {"folder": str(a.folder), "frames": frames, "boxes": patrol.boxes_seen, "ladders": len(ladders), "paid": a.paid, "send": a.send,
            "checker_calls": walk.checker_calls, "tracks_not_reported": not_records, "detector": detector.name,
            "evidence_photos_with_people": patrol.photos_with_people, "today": today.isoformat(),
            "wall_seconds": round(time.perf_counter() - t0, 1)}
    (out / "run.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps(info, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
