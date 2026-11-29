#!/usr/bin/env python3
"""Run the whole pipeline: sensor source -> ladders -> records -> filled protocol -> evaluation.

    python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1
    python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1_truth --pose truth --map floorplan
    python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag
    python tools/run_patrol.py --source live --out out/patrol/live        (not possible yet: says what is missing)

sim   the patrol of ssp/mission.py in closed loop on the simulated robot:
        1. the mapping drive (tools/sim_teach.py, the teleoperator's stand-in) and the map built
           from it (ssp/mapping.py), unless --teach names a folder that has both already
        2. a fresh robot on the taught start walks the taught waypoints and inspects every ladder
           it finds, steered by LiDAR scans and IMU samples only
      --pose estimated (default): the pose comes from ssp/localize.py. --pose truth: from the simulator.
      --map built (default): plans on the grid of the built map. --map floorplan: on the site's floor plan.
      The two other values exist to compare with; they are the only places where the loop is given
      the truth. The item inspector is a stand-in that reads ground truth with injected errors
      (sim/standins.py). The label reader is a stand-in too, or with --label-reader java the team's
      Java label reader (OpenAI, needs OPENAI_API_KEY) on the rendered close-ups. Detector, geometry
      and tracking are real; the decision, the CSV, the PDFs and Telegram come from the Java
      protocol (protocol/). The truth is also used after the run, for scoring: navigation.json,
      evaluation.md.
bag   plays an extracted bag (tools/extract_frames.py, and tools/run_odometry.py for poses).
      Nothing can be driven, so no label close-up is possible and no item is judged.

Writes into --out: records.json, ladder_<id>.json, ladders/ (Java input), protocol.csv,
results.json, pdf/, photos/, run.json, and for sim ground_truth.json, navigation.json (every stop
and its reason, pose errors, collisions), trajectory.csv, top_view.png and evaluation.md
(tools/evaluate.py). --telegram sends every ladder (text, PDF, photos) and the site observations;
needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. Build the Java protocol first:
`gradle -p protocol jar`.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import math
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import maptype, openai_budget  # noqa: E402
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
        def view(sg):
            m = sg.measurement
            sh = m.shape if m is not None else None
            r3 = lambda v: None if v is None else round(float(v), 3)
            return {"frame": sg.frame, "range": r3(sg.range_m), "conf": r3(sg.conf), "whole": sg.whole, "sharpness": r3(sg.sharpness),
                    "valid": bool(m.valid) if m is not None else None, "angle": r3(m.angle_deg) if m is not None else None,
                    "top": r3(m.top_height_m) if m is not None else None, "planar": m.planar if m is not None else None,
                    **({"a_frame": sh.a_frame, "back_points": sh.back_points, "back_slope": r3(sh.back_slope), "back_gap": r3(sh.back_gap_m),
                        "back_meet": r3(sh.back_meet_m), "width_low": r3(sh.width_low_m), "width_top": r3(sh.width_top_m),
                        "wall_gap": r3(sh.wall_gap_m)} if sh is not None else {}), "box": [round(float(v), 1) for v in sg.box]}
        rows[-1].update(shape=list(t.shape()), kind=list(maptype.kind(t, patrol.map_points)), footprint_m=round(t.footprint_m(), 2), views=[view(sg) for sg in t.sightings])     # what the type was decided from
    return rows


def make_detector(a, out: Path):
    """--detector dino (default): Grounding DINO. yolo: YOLOv8 on Open Images, class "Ladder". -> (detector, its description)"""
    if a.detector == "dino":
        from ssp.detector import DinoLadderDetector
        d = DinoLadderDetector(log=out / "dino_boxes.csv", veto_dir=out / "vetoed")   # every candidate with its two scores
        return d, d.name
    from ssp.detector import YoloLadderDetector
    return YoloLadderDetector(a.weights, imgsz=a.imgsz), f"{a.weights} imgsz {a.imgsz}"


TEACH_SEED = 1000            # the mapping drive gets its own sensor noise: seed of the run + this
# Hard cap of OpenAI requests per run (cost guard): one count for everything, ssp/openai_budget.py.
# Senders: --label-reader java (sim) and --vision on (bag). One label read by the Java label
# command is 1 request to locate the label plus one per VLM run, and its HTTP client repeats a
# failed request once (protocol/.../label/OpenAiHttpClient.java): at most 2 * (runs + 1) requests.
# They are made in a Java process, so that worst case is counted before each read.
OPENAI_REQUEST_CAP = openai_budget.OPENAI_REQUEST_CAP


def label_read_cost(runs: int) -> int:
    return 2 * (runs + 1)


def label_reads_within_cap(runs: int, wanted: int) -> int:
    """How many labels the Java label reader may read in one run: `wanted`, cut to the cap."""
    return min(wanted, OPENAI_REQUEST_CAP // label_read_cost(runs))


class CountedLabelReader:
    """A label reader whose every read is counted against the cap first; at the cap it reads nothing."""

    def __init__(self, reader, cost: int):
        self.reader, self.cost = reader, cost

    def locate(self, obs):
        return self.reader.locate(obs)

    def read(self, obs):
        try:
            openai_budget.spend(self.cost, f"label read of {obs.name}")
        except openai_budget.CapReached as e:
            self.reader.errors.append(str(e))
            return None
        return self.reader.read(obs)

    def __getattr__(self, name):                         # calls, errors
        return getattr(self.reader, name)


def run_sim(a, out: Path) -> dict:
    import cv2
    import numpy as np
    import sim_teach                                       # tools/sim_teach.py
    from sim import closedloop, fixtures, generate, score, standins, truth
    from sim.adapters import sim_with
    from ssp import localize, mapping, mission, navconfig
    from ssp import observations as O
    from ssp.follow import Follower, FollowerConfig
    from ssp.imu import ImuTrack
    from ssp.planner import Planner, PlannerConfig

    site = generate.get_site(a.site)
    cfg = navconfig.load(a.config)
    geometry = navconfig.section(cfg, "robot", mission.Geometry)
    mission_cfg = navconfig.section(cfg, "mission", mission.MissionConfig)

    # 1. The mapping drive (a person with a joystick on the real robot) and the map built from it.
    teach = Path(a.teach) if a.teach else out / "teach"
    if not (teach / "clouds.csv").is_file():
        print(f"mapping drive -> {teach}", flush=True)
        sim_teach.record(teach, a.site, seed=a.seed + TEACH_SEED)
    if (teach / "map" / "meta.json").is_file():
        built = mapping.Map.load(teach / "map")
    else:
        print(f"map -> {teach / 'map'}", flush=True)
        built = mapping.build(mapping.Run.load(teach), threads=a.threads)
        built.save(teach / "map")
    # Where the map lies in the world. This is truth: used for scoring, and by --pose truth and --map floorplan.
    frame, fit = score.map_frame(built, teach)

    # 2. A fresh robot on the taught start, and the stack.
    # --disturb: how the simulated base reacts to commands, and people walking through (sim/disturb.py).
    robot, base = sim_with(a.disturb, disturb_seed=a.seed, site=site, seed=a.seed, build_dir=out / "sim_build")
    io = closedloop.SimIO(robot, base)
    imu = ImuTrack(keep_s=60.0)
    if a.pose == "estimated":
        localizer = localize.Localizer(localize.ScanMatcher(built.points, threads=a.threads),
                                       localize.start_pose(cfg["localisation"]["start_pose"], built), imu)
    else:
        localizer = closedloop.TruthLocalizer(io, frame, built.lidar_height_m)
    grid = built.grid if a.map == "built" else closedloop.floorplan_grid(site, frame, built.grid)
    planner = Planner(grid, navconfig.section(cfg, "planner", PlannerConfig))
    follower = Follower(navconfig.section(cfg, "follower", FollowerConfig), io.base.watchdog.limits, built.lidar_height_m)
    detector, detector_name = make_detector(a, out)
    patrol = Patrol(detector, out)
    reader, inspector = standins.MockLabelReader(a.seed), standins.MockInspector(a.seed)
    if a.label_reader == "java":
        from ssp.java_protocol import JavaLabelReader
        reads = label_reads_within_cap(a.label_runs, a.max_label_reads)
        print(f"Java label reader: at most {reads} label reads of {a.label_runs} runs (cap of {OPENAI_REQUEST_CAP} OpenAI requests per run)", flush=True)
        reader = CountedLabelReader(JavaLabelReader(reader, out / "label_reads", runs=a.label_runs, max_reads=reads),
                                    label_read_cost(a.label_runs))
    observer = fixtures.MockSiteObserver(a.seed) if site.fixtures else None
    if a.route == "scan":                                  # more frames while scanning: a turn passes a ladder quickly
        from ssp import coverage
        mission_cfg = dataclasses.replace(mission_cfg, look_every_s=coverage.SCAN_LOOK_EVERY_S, look_after_deg=coverage.SCAN_LOOK_AFTER_DEG)
    m = mission.Mission(io, localizer, imu, planner, follower, patrol, reader, inspector, geometry, mission_cfg, observer, site.date)
    taught = mission.centre_path(built.path, geometry)
    scan_stops = []
    if a.route == "scan":                                  # a few stops that see every wall and obstacle once (ssp/coverage.py)
        from ssp import coverage
        scan_stops = coverage.plan_stops(built.grid, planner, taught[:, :2], tuple(taught[0, :2]))
        route = coverage.route(planner, tuple(float(v) for v in taught[0]), scan_stops)
    else:                                                  # the whole mapping drive again
        route = mission.teach_waypoints(taught, mission_cfg.waypoint_every_m, mission_cfg.waypoint_every_deg,
                                        spot_deg=mission_cfg.waypoint_spot_deg)
    if a.max_waypoints:
        route = route[:a.max_waypoints]
    # The view: saved as view.rrd in every run unless --no-rrd; --view also opens the window. It only reads.
    view = None
    if not a.no_rrd:
        from ssp import viz
        s = robot.sensors
        camera = viz.camera_in_lidar((s.camera_ahead_of_lidar_m, s.colour_lateral_m, s.camera_height_m - s.lidar_height_m), s.camera_pitch_down_deg)
        view = viz.PatrolView(viz.Viewer(out / "view.rrd", spawn=a.view, name=f"ssp_patrol_{a.site}", scan_points=12000 if a.view else 4000),
                              rings=lambda: io.rings, truth=lambda: tuple(frame.to_map(np.array([io.lidar_truth()[:2]]))[0]),
                              scan_every=1 if a.view else 5, camera=camera)
        view.start(built, route)
        m.on_tick, m.on_frame = view.tick, view.frame
    stats = m.run(route)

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
    if view is not None:
        view.verdicts(records)
        view.viewer.close()
    # Ground truth, with the ladders' places in the frame the records use (the map's), for tools/evaluate.py.
    rows = truth.truth_rows(site)
    for row in rows:
        row["position_world"] = row["position_map"]
        row["position_map"] = [round(float(v), 3) for v in frame.to_map(np.array([row["position_world"]]))[0]]
    (out / "ground_truth.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    # Scoring of the navigation against the truth.
    errors = closedloop.pose_errors(m.track_log, io.truth, frame)
    # Collisions, counted two ways. The simulator's own count: contacts of its disc of 0.42 m around
    # the body centre (sim/robot.py, drive). And the same run looked at with the B2's outline.
    collisions = {"disc_0.42m": {**robot.collision_summary(),
                                 "with": sorted({f"{c.kind}: {c.what}" for c in robot.collisions})},
                  "body_outline": closedloop.body_contacts(io.truth, site)}
    nav = {"pose": a.pose, "map": a.map, "settings": str(a.config or navconfig.DEFAULT_PATH), "teach": str(teach), "map_against_truth": fit,
           "disturbances": base.disturb.describe() if base.disturb is not None else "none",
           "waypoints": stats["waypoints"], "waypoints_reached": stats["waypoints_reached"], "lost": stats["lost"],
           "stops": stats["stops"], "pose_errors": errors, "moves_refused_by_the_simulator": io.refused, "collisions": collisions,
           "planner_inflation_m": planner.config.inflate_m, "stop_strip_half_width_m": follower.config.stop_half_width_m,
           "events": m.events}
    (out / "navigation.json").write_text(json.dumps(nav, indent=1), encoding="utf-8")
    est, tru = np.array(m.track_log, float).reshape(-1, 5), np.array(io.truth, float).reshape(-1, 4)
    true_in_map = frame.to_map(tru[:, 1:3]) if len(tru) else np.zeros((0, 2))
    with open(out / "trajectory.csv", "w", encoding="utf-8") as f:
        f.write("stamp,x,y,yaw,valid,true_x,true_y,true_yaw\n")
        for e, t, xy in zip(est, tru, true_in_map):
            f.write(f"{e[0]:.3f},{e[1]:.4f},{e[2]:.4f},{e[3]:.5f},{int(e[4])},{xy[0]:.4f},{xy[1]:.4f},{t[3] - frame.turn:.5f}\n")

    # Top view: the true path, the path the localiser believed, where the pipeline put each
    # ladder (circle) and where it really is (cross).
    top = cv2.cvtColor(robot.overview(1600, 1000), cv2.COLOR_RGB2BGR)
    cam = robot.model.camera("overview")
    f_px = 500 / math.tan(math.radians(float(cam.fovy[0]) / 2))
    px = lambda x, y: (int(800 + f_px * (x - cam.pos[0]) / cam.pos[2]), int(500 - f_px * (y - cam.pos[1]) / cam.pos[2]))
    for p, q in zip(tru[:-1], tru[1:]):
        cv2.line(top, px(p[1], p[2]), px(q[1], q[2]), (40, 170, 60), 1, cv2.LINE_AA)                 # true: green
    believed = frame.to_world(est[:, 1:3]) if len(est) else np.zeros((0, 2))
    for p, q in zip(believed[:-1], believed[1:]):
        cv2.line(top, px(*p), px(*q), (0, 150, 240), 1, cv2.LINE_AA)                                 # believed: orange
    for row in rows:
        cv2.drawMarker(top, px(*row["position_world"]), (255, 255, 255), cv2.MARKER_TILTED_CROSS, 16, 2)
    colour = {"OK": (60, 170, 40), "PLEASE_CHECK": (0, 150, 240), "NOT_OK": (40, 40, 220)}
    for r in records:
        if r.position_map is None:
            continue
        wx, wy = frame.to_world(np.array([r.position_map]))[0]
        cv2.circle(top, px(wx, wy), 14, colour.get(r.verdict, (200, 200, 200)), 3)
        cv2.putText(top, r.ladder_id[-8:], (px(wx, wy)[0] + 16, px(wx, wy)[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    cv2.imwrite(str(out / "top_view.png"), top)
    robot.close()
    position = errors.get("position_error_m", {})
    return {"source": "sim", "site": a.site, "site_name": site.name, "sensor_preset": robot.sensors.name,
            "label_reader": ("Java label reader (OpenAI) on the rendered close-ups" if a.label_reader == "java"
                             else "MOCK: ground truth with injected errors (sim/standins.py)"),
            "label_reader_errors": getattr(reader, "errors", []),
            "item_inspector": "MOCK: ground truth with injected errors (sim/standins.py)",
            "pose": "estimated: every scan registered against the built map (ssp/localize.py)" if a.pose == "estimated" else "simulator truth",
            "map": "built from the mapping drive (ssp/mapping.py)" if a.map == "built" else "site floor plan (not built from sensor data)",
            "detector": detector_name, "reader_calls": reader.calls, "inspector_calls": inspector.calls,
            "route": a.route, "scan_stops": [{"x": round(st.x, 2), "y": round(st.y, 2), "headings_deg": [round(math.degrees(h)) for h in st.headings],
                                              "new_cells": st.new_cells} for st in scan_stops],
            "vlm_image_calls": reader.calls if a.label_reader == "java" else 0, **stats,
            "pose_error_rms_m": position.get("rms"), "pose_error_max_m": position.get("max"),
            "moves_refused_by_the_simulator": io.refused, "collisions": collisions,
            "frames_observed": patrol.frames_seen, "boxes": patrol.boxes_seen,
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
    from ssp.privacy import PersonDetector
    # A recording is looked at offline, with no clock running: dino sees every frame (yolo every
    # 2nd, as before). --every N thins it; dino then still takes every frame while the robot
    # stands (ssp.patrol.FrameSampler), which is what a live source will use with every 3rd frame.
    from ssp import maptype
    from ssp.patrol import FrameSampler
    every = a.every or (1 if a.detector == "dino" else 2)
    sampler = FrameSampler(every) if a.detector == "dino" and every > 1 else None
    source = FolderSource(a.folder, CameraMount(a.camera_ahead_of_lidar, a.camera_left_of_lidar), every=1 if sampler else every)
    detector, detector_name = make_detector(a, out)
    patrol = Patrol(detector, out, min_sightings=2,
                    anonymiser=None if a.no_blur else PersonDetector())   # its own weights, whatever finds the ladders
    patrol.map_points = maptype.scan_map(a.folder)          # the LiDAR scans of the drive in the frame of its poses
    print(f"LiDAR map: {'none (no scans or no trajectory)' if patrol.map_points is None else f'{len(patrol.map_points)} cells of 5 cm'}", flush=True)
    with_pose = 0
    for obs in source.frames():
        if sampler is not None and not sampler.use(obs):
            continue
        with_pose += obs.pose is not None
        if hasattr(detector, "frame"):
            detector.frame = obs.name
        patrol.observe(obs)
    vetoed = getattr(detector, "vetoed", [])
    for v in vetoed:
        print(f"vetoed as staircase: frame {v['frame']} box {v['box']} ladder {v['ladder']} staircase {v['staircase']} -> vetoed/{v.get('crop')}", flush=True)
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    # The team's visual model, one look per record at the sharpest close-up of its track
    # (tools/patrol_vision.py). --dry-vision only says which photo would be sent.
    vision, enrich = [], None
    if a.vision == "on" or a.dry_vision:
        import patrol_vision                               # tools/patrol_vision.py
        enrich = lambda records: vision.extend(patrol_vision.run(patrol, records, send=a.vision == "on" and not a.dry_vision))
    records, result = decide_and_write(patrol, today, Path(a.folder).name, pdf=not a.no_pdf, telegram=a.telegram, enrich=enrich)
    (out / "tracks.json").write_text(json.dumps(track_table(patrol), indent=1), encoding="utf-8")
    sent = sum(c.sent for c in vision)
    summary = [{"ladder_id": r.ladder_id, "type": r.ladder_type, "verdict": r.verdict, "angle_deg": None if r.angle.value_deg is None else round(r.angle.value_deg, 1),
                "sigma_deg": None if r.angle.sigma_deg is None else round(r.angle.sigma_deg, 1),
                "photo": r.photos[0] if r.photos else None, "position": r.position_map, "sightings": len(t.sightings),
                "why_type": maptype.kind(t, patrol.map_points)[1], "notes": [x for x in r.remarks if x.startswith(("seen twice", "angle to the floor", "no full view", "kind of ladder"))],
                "merged": patrol.merged_notes.get(n)} for n, (t, r) in enumerate(zip(patrol.tracks(), records), start=1)]
    for row in summary:
        print("record:", json.dumps(row, ensure_ascii=False), flush=True)
    once = [{"track": t.track_id, "sightings": len(t.sightings), "frames": [s.frame for s in t.sightings],
             "position": [round(v, 2) for v in t.position], "conf_max": round(max(s.conf for s in t.sightings), 2)} for t in patrol.seen_once()]
    for row in once:
        print("not a record (seen too rarely):", json.dumps(row), flush=True)
    inspector = "none" if not vision else (f"visual model ({sent} of {len(vision)} ladders sent to OpenAI)" if sent or not a.dry_vision
                                           else "none (--dry-vision: photos chosen, nothing sent)")
    return {"source": "bag", "folder": str(a.folder), "label_reader": "none (no close-up in a recording, no API key)",
            "item_inspector": inspector, "vision_photos": {c.ladder_id: c.crop for c in vision}, "ladders": summary,
            "vetoed_as_staircase": [{k: v for k, v in row.items()} for row in vetoed], "tracks_not_records": once,
            "openai_requests": openai_budget.spent(), "pose": "KISS-ICP trajectory (LiDAR), camera offset from the tape measure. CONFIRM",
            "detector": detector_name, "vlm_image_calls": sent, "frames_observed": patrol.frames_seen,
            "frames": (f"every {every}. frame while moving, every frame while standing still: {sampler.used} of {sampler.seen} used, "
                       f"{sampler.standing} standing still") if sampler else ("every frame" if every == 1 else f"every {every}. frame"),
            "frames_with_pose": with_pose, "boxes": patrol.boxes_seen, "tracks_unconfirmed": len(patrol.tracker.tracks),
            "people_blurred_in_evidence": not a.no_blur, "evidence_photos_with_people": patrol.photos_with_people,
            "records": len(records), "errors": result["errors"], "today": today.isoformat(), **notify_all(out, None, a.telegram)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", choices=("sim", "bag", "live"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--site", default="default", help="sim: default, s1..s5 or seed:<n>")
    ap.add_argument("--seed", type=int, default=0, help="sim: seed of the sensor noise and of the stand-in readers")
    ap.add_argument("--pose", choices=("estimated", "truth"), default="estimated", help="sim: where the pose comes from")
    ap.add_argument("--map", choices=("built", "floorplan"), default="built", help="sim: what is planned on")
    ap.add_argument("--teach", help="sim: folder of a mapping drive (tools/sim_teach.py), with map/ if built already; default <out>/teach")
    ap.add_argument("--config", help="sim: navigation settings (default: config/nav.yaml)")
    ap.add_argument("--route", choices=("scan", "taught"), default="scan",
                    help="sim: scan = a few stops that see every wall once (ssp/coverage.py); taught = walk the whole mapping drive again")
    ap.add_argument("--max-waypoints", type=int, default=0, help="sim: walk only the first N taught waypoints (a short try)")
    ap.add_argument("--disturb", help="sim: robustness case, e.g. delay, slow, fast, dead_band, slip, people, all, or a comma list (sim/disturb.py)")
    ap.add_argument("--view", action="store_true", help="sim: watch the run in Rerun (ssp/viz.py) while it goes")
    ap.add_argument("--no-rrd", action="store_true", help="sim: do not save <out>/view.rrd")
    ap.add_argument("--threads", type=int, default=0,
                    help="sim: threads for the registration; 0 = all cores (use 2 when several runs go side by side). "
                         "With 1 a repeated run gives the same result to the last bit; with more, the registration adds "
                         "its sums in an order that depends on the machine's load, and two runs differ in the 14th digit")
    ap.add_argument("--folder", help="bag: folder from tools/extract_frames.py")
    ap.add_argument("--every", type=int, default=0,
                    help="bag: use every Nth extracted frame (default: every frame with dino, every 2nd with yolo)")
    ap.add_argument("--date", help="bag: inspection date YYYY-MM-DD (default: today)")
    ap.add_argument("--camera-ahead-of-lidar", type=float, default=0.08, help="bag: metres, tape measure. CONFIRM")
    ap.add_argument("--camera-left-of-lidar", type=float, default=-0.012, help="bag: metres. CONFIRM")
    ap.add_argument("--detector", choices=("dino", "yolo"), default="dino",
                    help='what finds the ladders: dino (default) = Grounding DINO asked for "ladder .", and for "staircase ." to drop '
                         'what is a staircase (ssp/detector.py; needs requirements-vision.txt), or yolo (--weights, --imgsz)')
    ap.add_argument("--weights", default="yolov8m-oiv7.pt", help="--detector yolo: weights")
    ap.add_argument("--imgsz", type=int, default=640, help="--detector yolo: image size")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-blur", action="store_true", help="bag: do not blur people in the evidence photos")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--telegram", action="store_true",
                    help="send every ladder (Java protocol) and the site observations to Telegram")
    ap.add_argument("--vision", choices=("off", "on"), default="off",
                    help=f"bag: the visual model (OpenAI, costs money) looks once at every ladder's sharpest close-up; "
                         f"at most {OPENAI_REQUEST_CAP} OpenAI requests per run, then it stops")
    ap.add_argument("--dry-vision", action="store_true",
                    help="bag: print which photo of every ladder would be sent to the visual model; sends nothing, also with --vision on")
    ap.add_argument("--label-reader", choices=("mock", "java"), default="mock",
                    help="sim: stand-in (default) or the Java label reader on the rendered close-ups (OpenAI, costs money)")
    ap.add_argument("--label-runs", type=int, default=3, help="sim with --label-reader java: VLM runs per label")
    ap.add_argument("--max-label-reads", type=int, default=30,
                    help=f"sim with --label-reader java: cost guard; cut further so that a run sends at most {OPENAI_REQUEST_CAP} OpenAI requests")
    a = ap.parse_args()
    if a.label_reader == "java" and (a.label_runs < 1 or label_reads_within_cap(a.label_runs, a.max_label_reads) < 1):
        ap.error(f"--label-runs {a.label_runs}: not one label can be read within {OPENAI_REQUEST_CAP} OpenAI requests (use 1 to 4)")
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
