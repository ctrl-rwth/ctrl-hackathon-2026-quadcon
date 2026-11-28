#!/usr/bin/env python3
"""One table for closed-loop runs of several sites: navigation and inspection, per site and in total.

    python tools/nav_table.py out/closed/default out/closed/s1 ... [--old out/patrol/evaluation.json] [--out table.md]

Each folder is the --out of `tools/run_patrol.py --source sim`. Per site: ladders found and
FALSE OK (tools/evaluate.py, against ground truth), waypoints reached, pose error of the
localiser against the simulator's truth, the stops by reason, and the collisions counted two
ways (the simulator's disc of 0.42 m, and the B2's body outline; see sim/closedloop.py).
--old: the evaluation.json of the earlier truth-based runs, shown next to the new numbers.

    python tools/nav_table.py --cases out/robust/none out/robust/delay ...     # one site, one row per --disturb case
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import evaluate  # noqa: E402  (tools/evaluate.py)


def site_row(folder: Path) -> dict:
    nav = json.loads((folder / "navigation.json").read_text(encoding="utf-8"))
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    ev = evaluate.evaluate_site(folder)
    ladders = ev["ladders"]
    pos = nav["pose_errors"].get("position_error_m", {})
    stops, col = nav["stops"], nav.get("collisions") or {}
    disc, body = col.get("disc_0.42m", {}), col.get("body_outline", {})
    return {"site": run.get("site", folder.name), "pose": nav["pose"], "map": nav["map"],
            "ladders": len(ladders), "found": sum(l["found"] for l in ladders),
            "false_ok": sum(int(l["detail"]["false_ok"]) for l in ladders if l["found"]),
            "false_records": len(ev["false_records"]),
            "waypoints": nav["waypoints"], "reached": nav["waypoints_reached"], "lost": bool(nav["lost"]),
            "rms": pos.get("rms"), "max": pos.get("max"), "invalid_fixes": nav["pose_errors"].get("invalid", 0),
            "invalid_stops": stops.get("invalid", 0) + stops.get("stale pose", 0) + stops.get("watchdog", 0),
            "obstacle_stops": stops.get("obstacle", 0), "no_progress": stops.get("no progress", 0),
            "legs_given_up": stops.get("leg given up", 0), "no_plan": stops.get("no plan", 0),
            "disc": disc.get("collisions"), "disc_person": disc.get("person"), "body": body.get("contacts"),
            "clearance": body.get("least_clearance_m"), "labels_read": run.get("labels_read"), "seconds": run.get("seconds")}


def old_rows(path: Path) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for s in data.get("sites", []):
        ladders = s["ladders"]
        out[s["site"]] = {"found": sum(l["found"] for l in ladders), "ladders": len(ladders),
                          "false_ok": sum(int(l["detail"]["false_ok"]) for l in ladders if l["found"]),
                          "points": s["run"].get("survey_points"), "points_reached": s["run"].get("survey_points_reached"),
                          "labels_read": s["run"].get("labels_read"), "seconds": s["run"].get("sim_seconds")}
    return out


def table(rows: list[dict], old: dict[str, dict]) -> str:
    num = lambda v, f="{:.3f}": "-" if v is None else f.format(v)
    head = ["Site", "Ladders found", "old", "Waypoints reached", "old (survey points)", "Pose error RMS / max, m", "INVALID stops",
            "Obstacle stops", "No progress", "Legs given up", "Collisions: disc 0.42 m", "Body outline", "FALSE OK", "old", "Labels read", "old"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    total = {k: 0 for k in ("ladders", "found", "false_ok", "waypoints", "reached", "invalid_stops", "obstacle_stops", "no_progress",
                            "legs_given_up", "disc", "body", "labels_read")}
    old_total = {"found": 0, "ladders": 0, "false_ok": 0, "points": 0, "points_reached": 0, "labels_read": 0}
    worst = 0.0
    for r in rows:
        o = old.get(r["site"], {})
        for k in total:
            total[k] += r[k] or 0
        for k in old_total:
            old_total[k] += o.get(k) or 0
        worst = max(worst, r["max"] or 0.0)
        lines.append("| " + " | ".join([
            r["site"] + (" (LOST)" if r["lost"] else ""), f"{r['found']}/{r['ladders']}", f"{o['found']}/{o['ladders']}" if o else "-",
            f"{r['reached']}/{r['waypoints']}", f"{o['points_reached']}/{o['points']}" if o else "-",
            f"{num(r['rms'])} / {num(r['max'])}", str(r["invalid_stops"]), str(r["obstacle_stops"]), str(r["no_progress"]),
            str(r["legs_given_up"]), num(r["disc"], "{}"), num(r["body"], "{}"), str(r["false_ok"]), str(o["false_ok"]) if o else "-",
            num(r["labels_read"], "{}"), num(o.get("labels_read"), "{}") if o else "-"]) + " |")
    lines.append("| " + " | ".join([
        "**total**", f"**{total['found']}/{total['ladders']}**", f"{old_total['found']}/{old_total['ladders']}" if old else "-",
        f"**{total['reached']}/{total['waypoints']}**", f"{old_total['points_reached']}/{old_total['points']}" if old else "-",
        f"largest {worst:.3f}", str(total["invalid_stops"]), str(total["obstacle_stops"]), str(total["no_progress"]),
        str(total["legs_given_up"]), f"**{total['disc']}**", f"**{total['body']}**", f"**{total['false_ok']}**",
        str(old_total["false_ok"]) if old else "-", str(total["labels_read"]), str(old_total["labels_read"]) if old else "-"]) + " |")
    return "\n".join(lines)


def case_table(folders: list[Path]) -> str:
    """Runs of ONE site that differ in the disturbance (--disturb): one row per folder, named after it."""
    head = ["Case", "Disturbances", "Waypoints reached", "Pose error RMS / worst, m", "INVALID fixes", "Collisions: obstacle / person (disc 0.42 m)",
            "Moves the simulator refused", "Body outline contacts", "Obstacle stops", "No progress", "Legs given up", "Simulated s"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for folder in folders:
        nav = json.loads((folder / "navigation.json").read_text(encoding="utf-8"))
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        pos, stops = nav["pose_errors"].get("position_error_m", {}), nav["stops"]
        disc, body = nav["collisions"].get("disc_0.42m", {}), nav["collisions"].get("body_outline", {})
        what = nav.get("disturbances") or {}
        what = ", ".join(f"{k} {v}" for k, v in what.items()) if isinstance(what, dict) else str(what)
        lines.append("| " + " | ".join([
            folder.name + (" (LOST)" if nav["lost"] else ""), what or "none", f"{nav['waypoints_reached']}/{nav['waypoints']}",
            f"{pos.get('rms', float('nan')):.3f} / {pos.get('max', float('nan')):.3f}",
            f"{nav['pose_errors'].get('invalid', 0)}/{nav['pose_errors'].get('fixes', 0)}",
            f"{disc.get('obstacle', 0)} / {disc.get('person', 0)}", str(nav.get("moves_refused_by_the_simulator", 0)), str(body.get("contacts", 0)),
            str(stops.get("obstacle", 0)), str(stops.get("no progress", 0)), str(stops.get("leg given up", 0)), f"{run.get('seconds', 0):.0f}"]) + " |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--old", help="evaluation.json of the earlier truth-based runs")
    ap.add_argument("--cases", action="store_true", help="the folders are runs of one site with different --disturb: the robustness table")
    ap.add_argument("--out", help="also write the table to this file")
    a = ap.parse_args()
    if a.cases:
        text = case_table([Path(f) for f in a.folders])
        print(text)
        if a.out:
            Path(a.out).write_text(text + "\n", encoding="utf-8")
        return 0
    rows = [site_row(Path(f)) for f in a.folders]
    text = table(rows, old_rows(Path(a.old)) if a.old else {})
    print(text)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        Path(a.out).with_suffix(".json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
