#!/usr/bin/env python3
"""Before/after of the question sent to the visual checker, on full-view photos. PAID.

    python tools/prompt_compare.py --max-calls 16 photo1.jpg photo2.jpg ...

Per photo two requests: the team's prompt (ssp.visual_model.INSPECTION_PROMPT) and ours
(ssp.site_prompt.SITE_PROMPT). Counted per checklist item: OK / DEFECT / UNCLEAR before and
after, written to <out>/prompt_compare.md with every answer in <out>/answers.json.
2 x photos must fit into --max-calls or nothing is sent.

To show that the new prompt does not make OK easier for a real defect, at least one photo of a
ladder with a real defect has to be among the photos (--defect names it): for it the tool lists
every item that was DEFECT or UNCLEAR before and is OK after. Without such a photo that claim
is not tested, and the report says so.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--defect", nargs="*", default=[], help="photos (file names) that show a ladder with a real defect")
    ap.add_argument("--out", default=str(ROOT / "out/prompt_compare"))
    ap.add_argument("--max-calls", type=int, required=True)
    ap.add_argument("--reuse-before", help="answers.json of an earlier run: its 'before' answers are kept and only our prompt is asked again (1 request per photo)")
    a = ap.parse_args()
    earlier = json.loads(Path(a.reuse_before).read_text(encoding="utf-8")) if a.reuse_before else {}
    need = sum(1 if Path(p).name in earlier else 2 for p in a.photos)
    if need > a.max_calls:
        sys.exit(f"{need} requests needed, --max-calls allows {a.max_calls}: nothing sent.")
    if len(os.environ.get("OPENAI_API_KEY", "")) < 20:
        sys.exit("OPENAI_API_KEY is not set (or is a placeholder): nothing sent.")

    from PIL import Image

    from ssp import openai_budget, site_prompt, visual_model
    openai_budget.OPENAI_REQUEST_CAP = a.max_calls
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    answers: dict = {}
    remarks: dict = {}       # what the checker said about every DEFECT and UNCLEAR
    for photo in a.photos:
        with Image.open(photo) as im:
            image = im.convert("RGB")
        row, said = {}, {}
        for name, call in (("before", visual_model.analyze_ladder), ("after", site_prompt.analyze_ladder_site)):
            if name == "before" and Path(photo).name in earlier:
                row[name] = earlier[Path(photo).name]["before"]
                continue
            try:
                result, _ = call(image)
                row[name] = {i["id"]: i.get("finding") for i in result.get("items", [])}
                said[name] = {i["id"]: (i.get("remark") or i.get("requested_view") or "") for i in result.get("items", [])
                              if i.get("finding") in ("DEFECT", "UNCLEAR")}
            except Exception as e:
                row[name] = {"_error": f"{type(e).__name__}: {e}"[:200]}
        answers[Path(photo).name] = row
        remarks[Path(photo).name] = said
        (out / "remarks.json").write_text(json.dumps(remarks, indent=1, ensure_ascii=False), encoding="utf-8")
        (out / "answers.json").write_text(json.dumps(answers, indent=1), encoding="utf-8")      # after every photo

    items = sorted({i for r in answers.values() for side in r.values() for i in side if not i.startswith("_")})
    lines = [f"# Visual checker, before ({visual_model.INSPECTION_PROMPT_VERSION}) and after ({site_prompt.VERSION})", "",
             f"{len(a.photos)} photos, {openai_budget.spent()} requests sent.", "",
             "| Item | before: OK / DEFECT / UNCLEAR | after: OK / DEFECT / UNCLEAR |", "|---|---|---|"]
    for item in items:
        b = Counter(r["before"].get(item) for r in answers.values())
        c = Counter(r["after"].get(item) for r in answers.values())
        lines.append(f"| {item} | {b['OK']} / {b['DEFECT']} / {b['UNCLEAR']} | {c['OK']} / {c['DEFECT']} / {c['UNCLEAR']} |")
    lines += ["", "## Ladders with a real defect: items that became OK"]
    if not a.defect:
        lines.append("No photo was named with --defect: whether the new prompt makes OK easier for a real defect was NOT tested.")
    for name in a.defect:
        r = answers.get(Path(name).name)
        if r is None:
            lines.append(f"- {name}: not among the photos")
            continue
        eased = [i for i in items if r["before"].get(i) in ("DEFECT", "UNCLEAR") and r["after"].get(i) == "OK"]
        lines.append(f"- {Path(name).name}: " + (", ".join(f"{i} ({r['before'][i]} -> OK)" for i in eased) or "none"))
    (out / "prompt_compare.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
