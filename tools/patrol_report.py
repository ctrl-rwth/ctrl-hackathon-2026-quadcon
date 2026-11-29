#!/usr/bin/env python3
"""Short report of one simulated patrol folder (tools/run_patrol.py --source sim).

    python tools/patrol_report.py out/patrol/full_s1

Reads what the run wrote (run.json, navigation.json, evaluation.json, records.json, photos/)
and prints, and writes to <out>/patrol_report.md: ladders found against the ground truth,
contacts, the label close-ups (range, and the size of the label in the image where
ssp/label_crop.py finds it), times, and what in this run is simulated. It computes nothing new
about the ladders; the scoring is tools/evaluate.py's.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def main() -> int:
    out = Path(sys.argv[1])
    run, nav, ev = load(out / "run.json") or {}, load(out / "navigation.json") or {}, load(out / "evaluation.json") or {}
    records = load(out / "records.json") or []
    records = records.get("records", []) if isinstance(records, dict) else records
    truth = load(out / "ground_truth.json") or []
    lines = [f"# Simulated patrol: {out}", ""]
    if not run:
        lines.append("run.json is missing: the run did not finish.")
    lines += [f"- Site: {run.get('site')} ({run.get('site_name')}); settings: {nav.get('settings')}",
              f"- Pose: {run.get('pose')}", f"- Map: {run.get('map')}",
              f"- Waypoints reached: {run.get('waypoints_reached')} of {run.get('waypoints')}; lost: {run.get('lost') or 'no'}; "
              f"driven {float(run.get('metres_driven') or 0):.1f} m",
              f"- Time: {float(run.get('seconds') or 0):.0f} s simulated ({float(run.get('route_seconds') or 0):.0f} s on the route), "
              f"{float(run.get('wall_seconds') or 0):.0f} s on the wall clock",
              f"- Ladders in the ground truth: {len(truth)}; records written: {len(records)}; ladders inspected (stopped at): {run.get('ladders_inspected')}"]
    ladders = (ev.get("ladders") or ev.get("totals") or {}) if isinstance(ev, dict) else {}
    if ladders:
        lines.append(f"- Scoring (tools/evaluate.py): {json.dumps(ladders)[:600]}")
    elif (out / "evaluation.md").is_file():
        table = [ln for ln in (out / "evaluation.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| ") and ("Found" in ln or "**all**" in ln or "False OK" in ln)]
        lines += ["- Scoring (tools/evaluate.py):"] + ["  " + ln for ln in table[:3]]
    col = nav.get("collisions") or {}
    disc, body = col.get("disc_0.42m") or {}, col.get("body_outline") or {}
    lines += [f"- Contacts, simulator's disc of 0.42 m: {disc.get('collisions')} (with: {', '.join(disc.get('with') or []) or 'nothing'}); "
              f"contacts of the B2's outline {body.get('outline_m')}: {body.get('contacts')}, least clearance "
              f"{float(body.get('least_clearance_m') or 0):.2f} m; moves refused by the simulator: {nav.get('moves_refused_by_the_simulator')}",
              f"- Stops: {json.dumps(nav.get('stops') or {})}",
              f"- Pose error against the simulator's truth: rms {float((nav.get('pose_errors') or {}).get('position_error_m', {}).get('rms') or 0):.3f} m, "
              f"max {float((nav.get('pose_errors') or {}).get('position_error_m', {}).get('max') or 0):.3f} m",
              f"- Labels: located {run.get('labels_located')}, read {run.get('labels_read')}, no viewpoint {run.get('no_viewpoint')}", ""]

    # Label close-ups: what the record says, and what the cropper finds in the saved picture.
    lines += ["| Record | Verdict | Sticker found / readable | Next inspection | Label photo | Label in the photo (ssp/label_crop.py) | Reader's note |",
              "|---|---|---|---|---|---|---|"]
    try:
        import cv2

        from ssp.label_crop import best_label
    except Exception:
        cv2 = best_label = None
    for r in records:
        s = r.get("sticker") or {}
        photo = (s.get("evidence") or [None])[0]
        size = "no label photo"
        if photo and cv2 is not None:
            img = cv2.imread(str(out / "photos" / photo))
            crop = best_label(img) if img is not None else None
            size = "photo not found" if img is None else "not found by the cropper" if crop is None else f"{crop.long_px:.0f} x {crop.short_px:.0f} px"
        note = next((x for x in (r.get("remarks") or []) + (r.get("reasons") or []) if "px" in x or "label" in x.lower() or "Plakette" in x), "")
        lines.append(f"| {r.get('ladder_id')} | {r.get('verdict')} | {s.get('found')} / {s.get('readable')} | "
                     f"{s.get('next_month')}/{s.get('next_year')} | {photo or '-'} | {size} | {note[:110]} |")
    lines += ["", "What is simulated in this run: the robot's base (a disc that moves as commanded, no legs), the LiDAR, the IMU and "
              "the camera images (MuJoCo's renderer, drawn labels), the people. "
              f"Label reader: {run.get('label_reader')}. Item inspector: {run.get('item_inspector')}. "
              f"Detector: {run.get('detector')}. Real code in the loop: mapping, localisation, planning, following, the mission, "
              "the detector, the geometry, the tracker, the Java rules and the PDF.",
              f"Files: view.rrd {'yes' if (out / 'view.rrd').is_file() else 'NO'} (open with `rerun {out}/view.rrd`), "
              f"pdf/ {len(list((out / 'pdf').glob('*.pdf'))) if (out / 'pdf').is_dir() else 0} forms, top_view.png, navigation.json."]
    text = "\n".join(lines) + "\n"
    (out / "patrol_report.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
