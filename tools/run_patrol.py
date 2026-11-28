#!/usr/bin/env python3
"""Run the whole pipeline: sensor source -> ladders -> records -> filled protocol -> evaluation.

    python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1
    python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag
    python tools/run_patrol.py --source live --out out/patrol/live        (not possible yet: says what is missing)

sim   drives the simulated robot: survey, then a visit to every ladder found. The item inspector
      is a stand-in that reads ground truth with injected errors (sim/standins.py). The label
      reader is a stand-in too, or with --label-reader java the team's Java label reader (OpenAI,
      needs OPENAI_API_KEY) on the rendered close-ups. Detector, geometry, tracking are real; the
      decision, the CSV, the PDFs and Telegram come from the Java protocol (protocol/).
bag   plays an extracted bag (tools/extract_frames.py, and tools/run_odometry.py for poses).
      Nothing can be driven, so no label close-up is possible and no item is judged.

Writes into --out: records.json, ladder_<id>.json, ladders/ (Java input), protocol.csv,
results.json, pdf/, photos/, run.json, and for sim ground_truth.json, top_view.png and
evaluation.md (tools/evaluate.py). --telegram sends every ladder (text, PDF, photos) and the
site observations; needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. Build the Java protocol first:
`gradle -p protocol jar`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp.interfaces import CameraMount, FolderSource, LiveSource, NotConfigured  # noqa: E402
from ssp.java_protocol import JavaProtocolError  # noqa: E402
from ssp.patrol import Patrol, decide_and_write  # noqa: E402


def track_table(patrol: Patrol) -> list[dict]:
    """Every track the tracker holds, confirmed or not: what the detector thought of it."""
    confirmed = {t.track_id for t in patrol.tracks()}
    vertical = {t.track_id for t in patrol.tracker.rejected_as_vertical()}
    rows = []
    for t in patrol.tracker.tracks:
        conf = [s.conf for s in t.sightings]
        rng = [s.range_m for s in t.sightings if s.range_m]
        rows.append({"track": t.track_id, "confirmed": t.track_id in confirmed, "rejected_vertical": t.track_id in vertical,
                     "sightings": len(conf),
                     "position": [round(v, 2) for v in t.position], "conf_max": round(max(conf), 2),
                     "conf_median": round(sorted(conf)[len(conf) // 2], 2), "range_min_m": round(min(rng), 2) if rng else None})
    return rows


def run_sim(a, out: Path) -> dict:
    import cv2
    from sim import fixtures, generate, mission, standins, truth
    from sim.robot import SimRobot
    from ssp import observations as O
    from ssp.detector import YoloLadderDetector

    site = generate.get_site(a.site)
    robot = SimRobot(site=site, seed=a.seed, build_dir=out / "sim_build")
    patrol = Patrol(YoloLadderDetector(a.weights, imgsz=a.imgsz), out)
    reader, inspector = standins.MockLabelReader(a.seed), standins.MockInspector(a.seed)
    if a.label_reader == "java":
        from ssp.java_protocol import JavaLabelReader
        reader = JavaLabelReader(reader, out / "label_reads", runs=a.label_runs, max_reads=a.max_label_reads)
    observer = fixtures.MockSiteObserver(a.seed) if site.fixtures else None
    stats = mission.run(robot, patrol, reader, inspector, observer=observer, today=site.date)
    site_obs = O.summarise(stats.pop("site_batches")) if observer else None
    records, result = decide_and_write(patrol, site.date, site.name, pdf=not a.no_pdf, telegram=a.telegram)
    if site_obs is not None:
        (out / "site_observations.json").write_text(json.dumps({
            "outcomes": {o.item.id: {"outcome": o.outcome, "note": o.note, "evidence": o.evidence, "confidence": o.confidence} for o in site_obs.outcomes},
            "urgent": [u.__dict__ for u in site_obs.urgent], "person_seen": site_obs.person_seen,
            "open_for_person": list(site_obs.open_for_person), "model_problems": site_obs.model_problems,
            "observer": "MOCK: ground truth with injected errors (sim/fixtures.py)", "observer_calls": observer.calls,
            "truth": fixtures.truth(site.fixtures)}, indent=1), encoding="utf-8")
    messages = notify_all(out, site_obs, a.telegram)
    (out / "tracks.json").write_text(json.dumps(track_table(patrol), indent=1), encoding="utf-8")
    rows = truth.truth_rows(site)
    (out / "ground_truth.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    # Top view: the path, where the pipeline put each ladder (circle) and where it really is (cross).
    top = cv2.cvtColor(robot.overview(1600, 1000), cv2.COLOR_RGB2BGR)
    cam = robot.model.camera("overview")
    f = 500 / math.tan(math.radians(float(cam.fovy[0]) / 2))
    px = lambda x, y: (int(800 + f * (x - cam.pos[0]) / cam.pos[2]), int(500 - f * (y - cam.pos[1]) / cam.pos[2]))
    path = stats.pop("path")
    for p, q in zip(path, path[1:]):
        cv2.line(top, px(*p), px(*q), (40, 170, 60), 1, cv2.LINE_AA)
    for row in rows:
        cv2.drawMarker(top, px(*row["position_map"]), (255, 255, 255), cv2.MARKER_TILTED_CROSS, 16, 2)
    colour = {"OK": (60, 170, 40), "PLEASE_CHECK": (0, 150, 240), "NOT_OK": (40, 40, 220)}
    for r in records:
        cv2.circle(top, px(*r.position_map), 14, colour.get(r.verdict, (200, 200, 200)), 3)
        cv2.putText(top, r.ladder_id[-8:], (px(*r.position_map)[0] + 16, px(*r.position_map)[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    cv2.imwrite(str(out / "top_view.png"), top)
    robot.close()
    return {"source": "sim", "site": a.site, "site_name": site.name, "sensor_preset": robot.sensors.name,
            "label_reader": ("Java label reader (OpenAI) on the rendered close-ups" if a.label_reader == "java"
                             else "MOCK: ground truth with injected errors (sim/standins.py)"),
            "label_reader_errors": getattr(reader, "errors", []),
            "item_inspector": "MOCK: ground truth with injected errors (sim/standins.py)",
            "pose": "simulator truth", "map": "site floor plan (not built from sensor data)",
            "detector": f"{a.weights} imgsz {a.imgsz}", "reader_calls": reader.calls, "inspector_calls": inspector.calls,
            "vlm_image_calls": reader.calls if a.label_reader == "java" else 0, **stats, "frames_observed": patrol.frames_seen, "boxes": patrol.boxes_seen,
            "records": len(records), "errors": result["errors"], "today": site.date.isoformat(), **messages}


def notify_all(out: Path, site_obs, telegram: bool) -> dict:
    """Site observations to the site manager, with --telegram (the ladders are sent by the Java
    protocol). Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID."""
    from ssp import notify
    n = notify.from_environment(out / "photos", enabled=telegram)
    if n.active and site_obs is not None:
        for u in site_obs.urgent:
            n.urgent(u.kind, u.note, u.frame)
        for o in site_obs.outcomes:
            if o.outcome == "problem":
                n.routine(o.item.id, f"Problem: {o.item.question} -> {o.note}")
        n.finish("Site observations")
    return {"notifier": "on" if n.active else "off (needs --telegram, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)",
            "messages_sent": n.count, "message_failures": len(n.failures)}


def run_bag(a, out: Path) -> dict:
    from ssp.detector import YoloLadderDetector
    from ssp.privacy import PersonDetector
    source = FolderSource(a.folder, CameraMount(a.camera_ahead_of_lidar, a.camera_left_of_lidar), every=a.every)
    patrol = Patrol(YoloLadderDetector(a.weights, imgsz=a.imgsz), out,
                    anonymiser=None if a.no_blur else PersonDetector())   # its own weights, whatever finds the ladders
    with_pose = 0
    for obs in source.frames():
        with_pose += obs.pose is not None
        patrol.observe(obs)
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    records, result = decide_and_write(patrol, today, Path(a.folder).name, pdf=not a.no_pdf, telegram=a.telegram)
    (out / "tracks.json").write_text(json.dumps(track_table(patrol), indent=1), encoding="utf-8")
    return {"source": "bag", "folder": str(a.folder), "label_reader": "none (no close-up in a recording, no API key)",
            "item_inspector": "none", "pose": "KISS-ICP trajectory (LiDAR), camera offset from the tape measure. CONFIRM",
            "detector": f"{a.weights} imgsz {a.imgsz}", "vlm_image_calls": 0, "frames_observed": patrol.frames_seen,
            "frames_with_pose": with_pose, "boxes": patrol.boxes_seen, "tracks_unconfirmed": len(patrol.tracker.tracks),
            "people_blurred_in_evidence": not a.no_blur, "evidence_photos_with_people": patrol.photos_with_people,
            "records": len(records), "errors": result["errors"], "today": today.isoformat(), **notify_all(out, None, a.telegram)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", choices=("sim", "bag", "live"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--site", default="default", help="sim: default, s1..s5 or seed:<n>")
    ap.add_argument("--seed", type=int, default=0, help="sim: seed of the sensor noise and of the stand-in readers")
    ap.add_argument("--folder", help="bag: folder from tools/extract_frames.py")
    ap.add_argument("--every", type=int, default=2, help="bag: use every Nth extracted frame")
    ap.add_argument("--date", help="bag: inspection date YYYY-MM-DD (default: today)")
    ap.add_argument("--camera-ahead-of-lidar", type=float, default=0.08, help="bag: metres, tape measure. CONFIRM")
    ap.add_argument("--camera-left-of-lidar", type=float, default=-0.012, help="bag: metres. CONFIRM")
    ap.add_argument("--weights", default="yolov8m-oiv7.pt")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-blur", action="store_true", help="bag: do not blur people in the evidence photos")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--telegram", action="store_true",
                    help="send every ladder (Java protocol) and the site observations to Telegram")
    ap.add_argument("--label-reader", choices=("mock", "java"), default="mock",
                    help="sim: stand-in (default) or the Java label reader on the rendered close-ups (OpenAI, costs money)")
    ap.add_argument("--label-runs", type=int, default=3, help="sim with --label-reader java: VLM runs per label")
    ap.add_argument("--max-label-reads", type=int, default=30, help="sim with --label-reader java: cost guard")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    try:
        if a.source == "sim":
            info = run_sim(a, out)
        elif a.source == "bag":
            if not a.folder:
                ap.error("--source bag needs --folder")
            info = run_bag(a, out)
        else:
            LiveSource()
            return 2
    except NotConfigured as e:
        print(f"not configured: {e}")
        return 2
    except JavaProtocolError as e:
        print(f"protocol: {e}")
        return 1
    info["wall_seconds"] = round(time.perf_counter() - t0, 1)
    (out / "run.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in info.items() if k not in ("errors",)}, indent=1))
    if info["errors"]:
        print("errors:", *info["errors"], sep="\n  ")
    if a.source == "sim" and not a.no_eval:
        import subprocess
        subprocess.run([sys.executable, str(Path(__file__).with_name("evaluate.py")), str(out)], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
