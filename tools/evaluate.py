#!/usr/bin/env python3
"""Compare what the patrol wrote with the simulator's ground truth.

    python tools/evaluate.py out/patrol/s1                       -> out/patrol/s1/evaluation.md
    python tools/evaluate.py out/patrol/s1 out/patrol/s2 ... --out out/patrol/evaluation.md

Per site and overall: ladders found / missed / duplicated / false; per checklist field
correct / wrong / left open; the angle errors; and the number of FALSE OK (ground truth not
safe, verdict OK), which has to be 0. The ten worst cases are listed with their photos.

"Left open" means the record says nothing definite (not seen, unreadable, uncertain, not
assessed): that costs a person a look. "Wrong" means the record states something that is not true.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

MATCH_RADIUS_M = 1.2
FIELDS = ("type", "material", "rung_count", "inventory_number", "manufacturer", "article_number", "sticker",
          "angle", "base_height", "items", "verdict")


def sticker_state(s: dict) -> str:
    if s.get("found") is None:
        return "not_seen"
    if s.get("found") is False:
        return "missing"
    for flag, name in (("dirty", "dirty"), ("torn", "torn"), ("grid_empty", "empty")):
        if s.get(flag):
            return name
    if not s.get("readable") or not s.get("next_month") or not s.get("next_year"):
        return "unreadable"
    return f"{s['next_month']:02d}/{s['next_year']}"


def compare(rec: dict, row: dict) -> dict:
    """Field by field: 'correct', 'wrong' or 'open', plus details for the report."""
    truth = row["record"]
    out, detail = {}, {}

    def simple(name, got, want, unknown=(None, "", "unknown")):
        out[name] = "open" if got in unknown else ("correct" if got == want else "wrong")
        if out[name] == "wrong":
            detail[name] = f"{got} (truth {want})"

    simple("type", rec.get("ladder_type"), truth["ladder_type"])
    simple("material", rec.get("material"), truth["material"])
    simple("rung_count", rec.get("rung_count"), truth["rung_count"])
    for name in ("inventory_number", "manufacturer", "article_number"):
        if truth.get(name):
            simple(name, rec.get(name), truth[name])
    got, want = sticker_state(rec["sticker"]), sticker_state(truth["sticker"])
    if got == want:
        out["sticker"] = "correct"
    elif got in ("not_seen", "unreadable"):
        out["sticker"] = "open"
    else:
        out["sticker"] = "wrong"
        detail["sticker"] = f"{got} (truth {want})"
    if truth["angle"]["value_deg"] is not None:
        a = rec["angle"]["value_deg"]
        if a is None:
            out["angle"] = "open"
        else:
            err = a - truth["angle"]["value_deg"]
            detail["angle_error_deg"] = err
            detail["angle_sigma_deg"] = rec["angle"]["sigma_deg"]
            out["angle"] = "correct" if abs(err) <= 2.0 * (rec["angle"]["sigma_deg"] or 0.0) else "wrong"
    b, tb = rec.get("base_height_m"), truth["base_height_m"]
    if b is None:
        out["base_height"] = "open"
    elif abs(b - tb) <= 0.03:
        out["base_height"] = "correct"
    else:
        out["base_height"] = "wrong"
        detail["base_height"] = f"{b:.2f} m (truth {tb:.2f} m)"
        detail["base_says_floor_but_raised"] = b <= 0.03 < tb
    items = Counter()
    for item_id, t in truth["items"].items():
        r = rec["items"].get(item_id, {"status": "not_assessed"})
        if t["status"] == "not_applicable" or t["status"] == "not_assessed":
            continue                                    # nothing to get right, or nobody can from a picture
        if r["status"] in ("uncertain", "not_assessed", "not_applicable"):
            items["open"] += 1
        elif r["status"] == t["status"]:
            items["correct"] += 1
        else:
            items["wrong"] += 1
            kind = "missed_defect" if t["status"] == "defect" else "false_defect"
            items[kind] += 1
            detail.setdefault("items", []).append(f"{item_id}: {r['status']} (truth {t['status']})")
        if t["status"] == "defect" and r["status"] == "defect":
            items["defect_found"] += 1
        if t["status"] == "defect":
            items["defects"] += 1
    out["items"] = dict(items)
    out["verdict"] = "correct" if rec.get("verdict") == row["truth_verdict"] else "different"
    detail["verdict"] = f"{rec.get('verdict')} (truth {row['truth_verdict']})"
    # OK is false when the ladder is not safe, or when the ground truth's verdict is anything but OK
    # (NOT_OK or PLEASE_CHECK): nothing may make OK easier to reach than the truth does.
    detail["false_ok"] = rec.get("verdict") == "OK" and (not row["truth_safe"] or row.get("gt_verdict", row["truth_verdict"]) != "OK")
    detail["false_alarm"] = rec.get("verdict") == "NOT_OK" and row["truth_safe"]
    return {"fields": out, "detail": detail}


def evaluate_site(folder: Path) -> dict:
    records = json.loads((folder / "records.json").read_text(encoding="utf-8"))
    rows = json.loads((folder / "ground_truth.json").read_text(encoding="utf-8"))
    run = json.loads((folder / "run.json").read_text(encoding="utf-8")) if (folder / "run.json").is_file() else {}
    used: set[int] = set()
    ladders = []
    for row in rows:
        near = sorted(((math.dist(r["position_map"], row["position_map"]), i) for i, r in enumerate(records)
                       if i not in used and r.get("position_map")), key=lambda t: t[0])
        near = [(d, i) for d, i in near if d <= MATCH_RADIUS_M]
        entry = {"ladder_id": row["ladder_id"], "state": row["state"], "kind": row["kind"], "truth_safe": row["truth_safe"],
                 "truth_verdict": row["truth_verdict"], "found": bool(near), "duplicates": max(0, len(near) - 1)}
        if near:
            d, i = near[0]
            used.update(j for _, j in near)
            rec = records[i]
            entry.update(position_error_m=d, record_id=rec["ladder_id"], verdict=rec.get("verdict"), reasons=rec.get("reasons", []),
                         photos=rec.get("photos", []) + rec["sticker"].get("evidence", []), **compare(rec, row))
        ladders.append(entry)
    false = [{"record_id": r["ladder_id"], "position_map": r.get("position_map"), "verdict": r.get("verdict"),
              "photos": r.get("photos", [])} for i, r in enumerate(records) if i not in used]
    return {"folder": str(folder), "site": run.get("site", folder.name), "run": run, "ladders": ladders, "false_records": false,
            "observations": evaluate_observations(folder)}


def evaluate_observations(folder: Path) -> dict | None:
    """Fire-safety items: what the patrol reported against what is on the simulated site.

    truth 'fine' or 'problem' must be reported as such; truth 'absent' (nothing there to see)
    must be 'please_check'. Reporting 'please_check' for something that is there is 'open';
    everything else is 'wrong'. Every urgent observation is a false alarm: the sites have none."""
    path = folder / "site_observations.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    expected = {"fine": "fine", "problem": "problem", "absent": "please_check"}
    items = {}
    for item_id, truth in data["truth"].items():
        got = data["outcomes"][item_id]["outcome"]
        result = "correct" if got == expected[truth] else ("open" if got == "please_check" else "wrong")
        items[item_id] = {"truth": truth, "reported": got, "result": result, "note": data["outcomes"][item_id]["note"]}
    return {"items": items, "urgent_false_alarms": len(data["urgent"]), "observer": data.get("observer"),
            "model_problems": len(data.get("model_problems", []))}


def summarise(sites: list[dict]) -> dict:
    s = {"ladders": 0, "found": 0, "missed": 0, "duplicates": 0, "false_records": 0, "false_ok": 0, "false_alarm": 0,
         "base_says_floor_but_raised": 0}
    fields: dict[str, Counter] = defaultdict(Counter)
    items, verdicts, angle_err, by_state = Counter(), Counter(), [], defaultdict(Counter)
    for site in sites:
        s["false_records"] += len(site["false_records"])
        for l in site["ladders"]:
            s["ladders"] += 1
            s["found" if l["found"] else "missed"] += 1
            s["duplicates"] += l["duplicates"]
            by_state[l["state"]]["found" if l["found"] else "missed"] += 1
            if not l["found"]:
                verdicts[(l["truth_verdict"], "(not found)")] += 1
                continue
            verdicts[(l["truth_verdict"], l["verdict"])] += 1
            by_state[l["state"]][l["verdict"]] += 1
            s["false_ok"] += int(l["detail"]["false_ok"])
            s["false_alarm"] += int(l["detail"]["false_alarm"])
            s["base_says_floor_but_raised"] += int(l["detail"].get("base_says_floor_but_raised", False))
            for name, value in l["fields"].items():
                if name == "items":
                    items.update(value)
                elif name != "verdict":
                    fields[name][value] += 1
            if "angle_error_deg" in l["detail"]:
                angle_err.append((l["detail"]["angle_error_deg"], l["detail"]["angle_sigma_deg"]))
    obs_items: dict[str, Counter] = defaultdict(Counter)
    s["urgent_false_alarms"] = 0
    for site in sites:
        if site.get("observations"):
            s["urgent_false_alarms"] += site["observations"]["urgent_false_alarms"]
            for item_id, v in site["observations"]["items"].items():
                obs_items[item_id][v["result"]] += 1
                obs_items[item_id][f"truth_{v['truth']}"] += 1
    return {"totals": s, "fields": {k: dict(v) for k, v in fields.items()}, "items": dict(items),
            "observations": {k: dict(v) for k, v in obs_items.items()},
            "verdicts": {f"{t} -> {v}": n for (t, v), n in sorted(verdicts.items())}, "angle_errors": angle_err,
            "by_state": {k: dict(v) for k, v in sorted(by_state.items())}}


def worst_cases(sites: list[dict], n: int = 10) -> list[dict]:
    cases = []
    for site in sites:
        for l in site["ladders"]:
            if not l["found"]:
                cases.append((80, site, l, "ladder not found"))
                continue
            d, score, why = l["detail"], 0, []
            if d["false_ok"]:
                score, why = score + 100, why + ["FALSE OK"]
            if d.get("base_says_floor_but_raised"):
                score, why = score + 70, why + ["says on the floor, stands on a pallet"]
            if d["false_alarm"]:
                score, why = score + 50, why + ["NOT_OK on a ladder with nothing wrong"]
            if l["duplicates"]:
                score, why = score + 40, why + [f"{l['duplicates']} duplicate record(s)"]
            wrong = [k for k, v in l["fields"].items() if v == "wrong"]
            if l["fields"]["items"].get("missed_defect"):
                score, why = score + 35, why + ["defect not seen: " + "; ".join(d.get("items", []))]
            if l["fields"]["items"].get("false_defect"):
                score, why = score + 20, why + ["defect reported that is not there"]
            if wrong:
                score, why = score + 10 * len(wrong), why + ["wrong: " + ", ".join(f"{k} = {d.get(k, '')}" for k in wrong)]
            if l["fields"]["verdict"] != "correct" and not why:
                score, why = score + 5, why + [f"verdict {d['verdict']}"]
            if score:
                cases.append((score, site, l, "; ".join(why)))
        for f in site["false_records"]:
            cases.append((45, site, {"ladder_id": "-", "state": "no ladder here", "record_id": f["record_id"],
                                      "verdict": f["verdict"], "photos": f["photos"], "kind": "-"}, "record for something that is not a ladder"))
    cases.sort(key=lambda c: -c[0])
    return [{"score": s, "site": site["site"], "folder": site["folder"], "ladder": l, "why": why} for s, site, l, why in cases[:n]]


def markdown(sites: list[dict], out_path: Path) -> str:
    total = summarise(sites)
    t = total["totals"]
    lines = ["# Evaluation against the simulator's ground truth", ""]
    runs = [s["run"] for s in sites if s["run"]]
    if runs:
        lines += [f"Label reader: {runs[0].get('label_reader')}. Item inspector: {runs[0].get('item_inspector')}.",
                  f"Detector: {runs[0].get('detector')}. Pose: {runs[0].get('pose')}. Map: {runs[0].get('map')}.", ""]
    lines += [f"**False OK (ground truth not safe, verdict OK): {t['false_ok']}** (must be 0)", "",
              "## Ladders", "", "| Site | Ladders | Found | Missed | Duplicate records | Records without a ladder | False OK | NOT_OK on a sound ladder |",
              "|---|---|---|---|---|---|---|---|"]
    for site in sites:
        s = summarise([site])["totals"]
        lines.append(f"| {site['site']} | {s['ladders']} | {s['found']} | {s['missed']} | {s['duplicates']} | {s['false_records']} | "
                     f"{s['false_ok']} | {s['false_alarm']} |")
    lines.append(f"| **all** | {t['ladders']} | {t['found']} | {t['missed']} | {t['duplicates']} | {t['false_records']} | "
                 f"{t['false_ok']} | {t['false_alarm']} |")
    lines += ["", "## Fields of the found ladders", "", "| Field | Correct | Wrong | Left open |", "|---|---|---|---|"]
    for name in FIELDS:
        if name in total["fields"]:
            f = total["fields"][name]
            lines.append(f"| {name} | {f.get('correct', 0)} | {f.get('wrong', 0)} | {f.get('open', 0)} |")
    it = total["items"]
    lines.append(f"| checklist items (all sub-items a camera can judge) | {it.get('correct', 0)} | {it.get('wrong', 0)} | {it.get('open', 0)} |")
    lines += ["", f"Defects present in the found ladders: {it.get('defects', 0)}; reported: {it.get('defect_found', 0)}; "
              f"overlooked and called ok: {it.get('missed_defect', 0)}; defects reported that are not there: {it.get('false_defect', 0)}.",
              f"Base height said \"on the floor\" for a ladder on a pallet: {t['base_says_floor_but_raised']}.", ""]
    errs = total["angle_errors"]
    if errs:
        e = sorted(abs(x[0]) for x in errs)
        within = sum(1 for err, sig in errs if abs(err) <= (sig or 0))
        lines += ["## Leaning angle", "",
                  f"{len(errs)} leaning ladders with a measured angle. Absolute error: median {e[len(e) // 2]:.1f} deg, "
                  f"largest {e[-1]:.1f} deg. Within the reported sigma: {within} of {len(errs)}.",
                  "Errors (measured - true, deg): " + ", ".join(f"{err:+.1f}" for err, _ in sorted(errs)), ""]
    lines += ["## Verdicts (truth -> pipeline)", "", "| Truth -> pipeline | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in total["verdicts"].items()]
    lines += ["", "## By state", "", "| State | Found | Missed | OK | PLEASE_CHECK | NOT_OK |", "|---|---|---|---|---|---|"]
    for state, c in total["by_state"].items():
        lines.append(f"| {state} | {c.get('found', 0)} | {c.get('missed', 0)} | {c.get('OK', 0)} | {c.get('PLEASE_CHECK', 0)} | {c.get('NOT_OK', 0)} |")
    if total["observations"]:
        observer = next((s["observations"]["observer"] for s in sites if s.get("observations")), "")
        lines += ["", "## Site observations (first aid and fire protection)", "",
                  f"Observer: {observer}. None of this was tested on the real course.", "",
                  f"**Urgent observations reported: {t['urgent_false_alarms']}** (the sites contain none, so each one is a false alarm; target 0)", "",
                  "| Item | Sites where it is fine / a problem / not there | Correct | Wrong | Left open |", "|---|---|---|---|---|"]
        for item_id, c in total["observations"].items():
            lines.append(f"| {item_id} | {c.get('truth_fine', 0)} / {c.get('truth_problem', 0)} / {c.get('truth_absent', 0)} | "
                         f"{c.get('correct', 0)} | {c.get('wrong', 0)} | {c.get('open', 0)} |")
        wrong = [f"{s['site']} {k}: reported {v['reported']}, truth {v['truth']} ({v['note']})" for s in sites if s.get("observations")
                 for k, v in s["observations"]["items"].items() if v["result"] == "wrong"]
        if wrong:
            lines += ["", "Wrong: " + "; ".join(wrong) + "."]
    lines += ["", "## The ten worst cases", ""]
    for k, c in enumerate(worst_cases(sites), start=1):
        l = c["ladder"]
        lines.append(f"{k}. **{c['site']} {l['ladder_id']}** ({l.get('kind', '')}, {l['state']}): {c['why']}. "
                     f"Record {l.get('record_id', '-')}, verdict {l.get('verdict', '-')}.")
        for p in dict.fromkeys(l.get("photos", [])[:2]):
            rel = Path(c["folder"]).resolve() / "photos" / p
            try:
                rel = Path(*[".."] * 0) / rel.relative_to(out_path.parent.resolve())
            except ValueError:
                pass
            lines.append(f"   ![{p}]({rel})")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ the hard set (sim/hardset.py)
# A record belongs to the nearest thing on the site, ladder or not, measured to its floor
# rectangle. A record further than this from every ladder is never a ladder's.
LADDER_ASSIGN_M = 0.5        # CONFIRM: a two-sided stepladder's records 1.3 m apart are both within its footprint + 0.5 m
OBJECT_ASSIGN_M = 0.8        # further than this from everything: class "elsewhere". CONFIRM


def rect_distance(xy, centre, size, yaw_deg) -> float:
    """Distance from a point to a rectangle on the floor (0 inside)."""
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    dx, dy = xy[0] - centre[0], xy[1] - centre[1]
    ex = max(abs(c * dx + s * dy) - size[0] / 2, 0.0)
    ey = max(abs(-s * dx + c * dy) - size[1] / 2, 0.0)
    return math.hypot(ex, ey)


def hardset_folder(folder: Path) -> dict:
    """One hard-set run folder -> one row per ground-truth ladder and the false records by class."""
    records = json.loads((folder / "records.json").read_text(encoding="utf-8"))
    rows = json.loads((folder / "ground_truth.json").read_text(encoding="utf-8"))
    objects = json.loads((folder / "objects.json").read_text(encoding="utf-8"))
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    owner: list[tuple[str, object]] = []            # per record: ("ladder", row index) | ("object", class) | ("elsewhere", None)
    for r in records:
        if not r.get("position_map"):
            owner.append(("elsewhere", None))
            continue
        lad = [(rect_distance(r["position_map"], row["footprint"]["centre"], row["footprint"]["size"], row["footprint"]["yaw_deg"]), i)
               for i, row in enumerate(rows)]
        obj = [(rect_distance(r["position_map"], o["centre"], o["size"], o["yaw_deg"]), o["class"]) for o in objects]
        best_l = min(lad, default=(math.inf, None))
        best_o = min(obj, default=(math.inf, None))
        if best_l[0] <= LADDER_ASSIGN_M and best_l[0] <= best_o[0] + 1e-9:
            owner.append(("ladder", best_l[1]))
        elif best_o[0] <= OBJECT_ASSIGN_M:
            owner.append(("object", best_o[1]))
        elif best_l[0] <= LADDER_ASSIGN_M:
            owner.append(("ladder", best_l[1]))
        else:
            owner.append(("elsewhere", None))
    ladders = []
    for i, row in enumerate(rows):
        mine = [records[k] for k, (kind, idx) in enumerate(owner) if kind == "ladder" and idx == i]
        entry = {"site": run["site"], "ladder_id": row["ladder_id"], "state": row["state"], "kind": row["kind"],
                 "setup": row.get("setup"), "truth_verdict": row["truth_verdict"], "gt_verdict": row.get("gt_verdict", row["truth_verdict"]),
                 "detected": bool(mine), "records": len(mine), "duplicates": max(0, len(mine) - 1)}
        if mine:
            centre = row["footprint"]["centre"]
            rec = min(mine, key=lambda r: math.dist(r["position_map"], centre))
            got_type = rec.get("ladder_type") or "unknown"
            entry["type"] = got_type
            entry["type_result"] = "open" if got_type in ("unknown", "", None) else ("correct" if got_type == row["record"]["ladder_type"] else "wrong")
            a, ta = rec["angle"].get("value_deg"), row["record"]["angle"].get("value_deg")
            entry["angle_deg"] = a
            entry["angle_error_deg"] = (a - ta) if a is not None and ta is not None else None
            # A leaning angle on a ladder that is not set up leaning (standing, lying) is a pipeline bug, whatever its value.
            entry["angle_on_standing"] = a is not None and row.get("setup") == "standing"
            b = rec.get("base_height_m")
            entry["base_error_m"] = None if b is None else b - row["base_height_m"]
            entry["verdict"] = rec.get("verdict")
            entry["false_ok"] = rec.get("verdict") == "OK" and (not row["truth_safe"] or entry["gt_verdict"] != "OK")
            entry["duplicate_positions"] = [r["position_map"] for r in mine]
        ladders.append(entry)
    false = Counter(str(cls) if kind == "object" else "elsewhere" for kind, cls in owner if kind != "ladder")
    return {"site": run["site"], "mode": run["mode"], "title": run.get("title", ""), "why": run.get("why", ""),
            "frames": run.get("frames"), "records": len(records), "ladders": ladders, "false_by_class": dict(false)}


def hardset_markdown(results: dict[str, list[dict]]) -> str:
    """results: mode -> per-site results of hardset_folder."""
    lines = ["# Hard set (sim/hardset.py)", "",
             "Simulation, YOLO or DINO as named in run.json, camera at fixed poses, true pose. Not evidence for the real robot.", ""]
    for mode, sites in results.items():
        n_false_ok = sum(int(l.get("false_ok", False)) for s in sites for l in s["ladders"])
        lines += [f"## Mode {mode}", "", f"**False OK: {n_false_ok}** (must be 0)", "",
                  "| Site | Ladder | State | Truth type | Detected | Duplicate records | Type | Angle | Base error | Verdict (truth) |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for s in sites:
            for l in s["ladders"]:
                if not l["detected"]:
                    lines.append(f"| {s['site']} | {l['ladder_id']} | {l['state']} | {l['kind']} | **no** | - | - | - | - | - ({l['gt_verdict']}) |")
                    continue
                if l["angle_on_standing"]:
                    angle = f"**{l['angle_deg']:.1f} deg on a ladder that is not leaning**"
                elif l["angle_error_deg"] is not None:
                    angle = f"{l['angle_error_deg']:+.1f} deg"
                else:
                    angle = "-" if l["setup"] == "standing" else "open"
                base = "open" if l["base_error_m"] is None else f"{l['base_error_m']:+.2f} m"
                dup = f"**{l['duplicates']}**" if l["duplicates"] else "0"
                typ = l["type"] if l["type_result"] != "wrong" else f"**{l['type']}**"
                verdict = f"**{l['verdict']} FALSE OK**" if l["false_ok"] else l["verdict"]
                lines.append(f"| {s['site']} | {l['ladder_id']} | {l['state']} | {l['kind']} | yes | {dup} | {typ} | {angle} | {base} | {verdict} ({l['gt_verdict']}) |")
        lines.append("")
    # The tracks are the same in both modes: the false records are counted once.
    first = next(iter(results.values()))
    classes = sorted({c for s in first for c in s["false_by_class"]})
    lines += ["## Records without a ladder, by the object they are on", ""]
    if not classes:
        lines.append("None.")
    else:
        lines += ["| Site | " + " | ".join(classes) + " |", "|---|" + "---|" * len(classes)]
        for s in first:
            lines.append(f"| {s['site']} | " + " | ".join(str(s["false_by_class"].get(c, 0)) for c in classes) + " |")
        lines.append("| **all** | " + " | ".join(str(sum(s["false_by_class"].get(c, 0) for s in first)) for c in classes) + " |")
    lines += ["", "## Sites", ""] + [f"- **{s['site']}** {s['title']}: {s['why']} ({s['frames']} frames)" for s in first]
    return "\n".join(lines) + "\n"


def find_weights(name: str) -> str:
    """The YOLO weights: as given, next to the repo, or one folder up; else the bare name (Ultralytics downloads it)."""
    root = Path(__file__).resolve().parent.parent
    for p in (Path(name), root / name, root.parent / name):
        if p.is_file():
            return str(p)
    return name


def run_hardset(out: Path, names: list[str], detector: str, weights: str) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import os
    os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
    from sim import hardset
    if detector == "dino":
        from ssp.detector import DinoLadderDetector
        det = DinoLadderDetector(log=out / "dino_boxes.csv")
        det_name = det.name
    else:
        from ssp.detector import YoloLadderDetector
        weights = find_weights(weights)
        det, det_name = YoloLadderDetector(weights), f"{Path(weights).name} imgsz 640"
    out.mkdir(parents=True, exist_ok=True)
    for name in names or hardset.NAMES:
        info = hardset.run_site(name, out, det, det_name)
        print(f"{info['site']}: {info['frames']} frames ({info['skipped']} poses skipped in collision), {info['records']} records", flush=True)
    return write_hardset(out)


def write_hardset(out: Path) -> int:
    results = {mode: [hardset_folder(f) for f in sorted((out / mode).iterdir()) if (f / "run.json").is_file()]
               for mode in ("bag", "inspect") if (out / mode).is_dir()}
    (out / "hardset.md").write_text(hardset_markdown(results), encoding="utf-8")
    (out / "hardset.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    false_ok = sum(int(l.get("false_ok", False)) for sites in results.values() for s in sites for l in s["ladders"])
    print(f"{out / 'hardset.md'}: FALSE OK {false_ok}")
    return 1 if false_ok else 0


def compare_hardset(a: Path, b: Path) -> str:
    """Before (a) -> after (b), per ladder and mode: what changed."""
    A = json.loads((a / "hardset.json").read_text(encoding="utf-8"))
    B = json.loads((b / "hardset.json").read_text(encoding="utf-8"))
    keys = ("detected", "duplicates", "type", "angle_deg", "base_error_m", "verdict", "false_ok")
    fmt = lambda v: f"{v:.2f}" if isinstance(v, float) else str(v)
    lines = [f"# Hard set: {a} -> {b}", "", "| Mode | Site | Ladder | Field | Before | After |", "|---|---|---|---|---|---|"]
    for mode in B:
        before = {(s["site"], l["ladder_id"]): l for s in A.get(mode, []) for l in s["ladders"]}
        for s in B[mode]:
            for l in s["ladders"]:
                old = before.get((s["site"], l["ladder_id"]), {})
                for k in keys:
                    if fmt(old.get(k)) != fmt(l.get(k)):
                        lines.append(f"| {mode} | {s['site']} | {l['ladder_id']} | {k} | {fmt(old.get(k))} | {fmt(l.get(k))} |")
    sum_a, sum_b = Counter(), Counter()                   # the tracks are the same in both modes: count one
    for s in next(iter(A.values()), []):
        sum_a.update(s["false_by_class"])
    for s in next(iter(B.values()), []):
        sum_b.update(s["false_by_class"])
    lines += ["", "| Records without a ladder on | Before | After |", "|---|---|---|"]
    lines += [f"| {c} | {sum_a.get(c, 0)} | {sum_b.get(c, 0)} |" for c in sorted(set(sum_a) | set(sum_b))]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--out", help="where to write the report (default: <folder>/evaluation.md; --hardset: out/hardset/run)")
    ap.add_argument("--hardset", nargs="*", metavar="SITE", help="run and score the hard set (sim/hardset.py), all sites or the named ones")
    ap.add_argument("--detector", choices=("yolo", "dino"), default="yolo", help="--hardset: detector (DINO is slow without CUDA)")
    ap.add_argument("--weights", default="yolov8m-oiv7.pt", help="--hardset --detector yolo: weights")
    ap.add_argument("--rescore", action="store_true", help="--hardset: only score the folders already in --out")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="two hard-set output folders: what changed")
    a = ap.parse_args()
    if a.compare:
        text = compare_hardset(Path(a.compare[0]), Path(a.compare[1]))
        print(text)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
        return 0
    if a.hardset is not None:
        out = Path(a.out or "out/hardset/run")
        return write_hardset(out) if a.rescore else run_hardset(out, a.hardset, a.detector, a.weights)
    if not a.folders:
        ap.error("give run folders, --hardset or --compare")
    sites = [evaluate_site(Path(f)) for f in a.folders]
    out = Path(a.out) if a.out else Path(a.folders[0]) / "evaluation.md"
    out.write_text(markdown(sites, out), encoding="utf-8")
    summary = summarise(sites)
    summary.pop("angle_errors")
    out.with_suffix(".json").write_text(json.dumps({"summary": summary, "sites": sites}, indent=1, default=str), encoding="utf-8")
    t = summary["totals"]
    print(f"{out}: {t['found']}/{t['ladders']} ladders found, {t['missed']} missed, {t['duplicates']} duplicates, "
          f"{t['false_records']} records without a ladder, FALSE OK {t['false_ok']}, false alarms {t['false_alarm']}, "
          f"urgent false alarms {t['urgent_false_alarms']}")
    print("verdicts:", summary["verdicts"])
    return 1 if t["false_ok"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
