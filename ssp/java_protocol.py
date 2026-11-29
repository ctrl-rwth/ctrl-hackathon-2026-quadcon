"""Bridge to the team's Java protocol (protocol/): the one place where verdicts are made.

The patrol (detector, geometry, tracker, item looks) fills LadderRecords. This module

    1. writes one ladder JSON per record in the protocol's input format (schema_version 1,
       protocol/README.md "Input format"),
    2. runs `java -jar protocol/build/libs/ladder-protocol.jar`, which decides and writes
       protocol.csv, results.json, pdf/ (nesseler's form) and, with telegram=True, sends every
       ladder to the boss (text, PDF, photos),
    3. reads results.json back into the records (verdict, reasons, open items), so that
       records.json and tools/evaluate.py keep working.

There is no second rule set in Python. JavaLabelReader puts the Java label reader (OpenAI,
measured on nesseler's photos) behind the patrol's LabelReader interface.

The jar must be built once: `gradle -p protocol jar`.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from .record import DEFECT, OK, UNCERTAIN, LadderRecord, Sticker

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "protocol" / "build" / "libs" / "ladder-protocol.jar"

TYPE_TO_JAVA = {"leaning": "LEANING_LADDER", "multipurpose": "MULTIPURPOSE_LADDER", "extension": "EXTENSION_LADDER",
                "platform": "PLATFORM_LADDER", "rope": "ROPE_LADDER", "sectional": "SECTION_LADDER",
                "step": "STEPLADDER", "stool": "STEP_STOOL", "other": "OTHER"}
JAVA_TO_TYPE = {v: k for k, v in TYPE_TO_JAVA.items()}
MATERIAL_TO_JAVA = {"aluminium": "ALUMINIUM", "steel": "STEEL", "plastic": "PLASTIC", "stainless": "STAINLESS_STEEL",
                    "wood": "WOOD"}
JAVA_TO_MATERIAL = {v: k for k, v in MATERIAL_TO_JAVA.items()}
TREAD_TO_JAVA = {"rungs": "RUNGS", "steps": "STEPS"}
STATUS_TO_JAVA = {OK: "OK", DEFECT: "DEFECT", UNCERTAIN: "UNCLEAR"}   # not_assessed / not_applicable: not sent

# Feet higher than this above the floor = standing on something (pallet). Same value as the
# patrol used before. CONFIRM with nesseler.
PALLET_MIN_HEIGHT_M = 0.05
# The patrol's fusion keeps a ladder type / material / base height only when no view contradicts
# it, but it carries no number. The Java rules need a confidence (threshold 0.8); this is the one
# given to such fused values. CONFIRM: replace by a real number once the models give one.
FUSED_CONFIDENCE = 0.9

VERDICTS = ("OK", "PLEASE_CHECK", "NOT_OK")
# Fields of the Java reader's "label" block that LadderRecord does not carry (ssp/record.py is the
# team contract and was not changed): handed from the reader to the protocol unchanged.
ID_MIN_CONFIDENCE = 0.80        # the Java rules' own threshold for "safely read" (Z3.1). CONFIRM
LABEL_PASS_THROUGH = ("ladder_type", "material", "tread_type", "ladder_id_barcode", "ladder_id_confidence",
                      "master_data_confidence")


class JavaProtocolError(RuntimeError):
    """The Java protocol could not run (no Java, no jar, fatal exit). Nothing was decided."""


def find_jar() -> Path:
    if not JAR.is_file():
        raise JavaProtocolError(f"{JAR} fehlt: einmal `gradle -p protocol jar` ausführen")
    if shutil.which("java") is None:
        raise JavaProtocolError("java nicht gefunden (Java 17 oder neuer installieren)")
    return JAR


_TAG_ROW: dict[tuple, str] = {}


def tag_item_id() -> str:
    """The checklist row a "DO NOT USE" tag is reported on: the row of its own (OUT_OF_USE_TAG,
    "Z4") if this jar has it, otherwise the fallback Z1 (RAILS_NO_PATCH).

    Z4 exists only in a jar built from branch oguz/nav (29 Nov); the team's own build does not
    know it and would drop the observation. The jar is asked, not assumed: the name is looked
    for in its CheckItem class. CONFIRM the row with Paul and Mara."""
    from . import tag_check
    key = (str(JAR), JAR.stat().st_mtime if JAR.is_file() else 0)
    if key not in _TAG_ROW:
        import zipfile
        try:
            with zipfile.ZipFile(JAR) as z:
                known = tag_check.TAG_ITEM_ID.encode() in z.read("quadcon/protocol/model/CheckItem.class")
        except (OSError, KeyError, zipfile.BadZipFile):
            known = False
        _TAG_ROW[key] = tag_check.TAG_ITEM_ID if known else tag_check.TAG_ITEM_FALLBACK
    return _TAG_ROW[key]


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name or "") or "ladder"


def _photo(name: Optional[str], photo_dir: Optional[Path], placeholder: Optional[Path]) -> Optional[str]:
    """Absolute path of an evidence file; the placeholder for evidence without a file (ground truth)."""
    if name:
        p = Path(name)
        if p.is_absolute() and p.is_file():
            return str(p)
        if photo_dir is not None and (photo_dir / name).is_file():
            return str((photo_dir / name).resolve())
    return str(placeholder.resolve()) if placeholder is not None else None


def to_ladder_json(rec: LadderRecord, inspected_at: dt.datetime, photo_dir: Optional[Path] = None,
                   placeholder: Optional[Path] = None, notes: Optional[list[str]] = None,
                   label_extra: Optional[dict] = None, extra_items: Optional[list[dict]] = None) -> dict:
    """One LadderRecord -> one ladder JSON of the Java protocol (schema_version 1).

    Only what the record knows is written; a missing field means "not known" and can never
    lead to OK. notes: doubts of the perception, each one makes the ladder at least PLEASE_CHECK.
    label_extra: the "label" block as the Java label reader wrote it. The record has no place for
    six of its fields (LABEL_PASS_THROUGH); without them the form's type, material and tread
    lines stayed empty and the reader's own confidences were lost. They are copied as read.
    extra_items: further observations in the Java input's own format ({"id", "finding",
    "confidence", "remark", "photo"}), added after the record's. The Java rules take the worst
    observation per checklist row, so a DEFECT here is not hidden by an OK of the record
    (used for the DO NOT USE block, ssp/tag_check.py)."""
    def photo(name):
        return _photo(name, photo_dir, placeholder)

    s = rec.sticker
    doc: dict = {"schema_version": 1, "inspected_at": inspected_at.isoformat(timespec="seconds")}
    if rec.photos and photo(rec.photos[0]):
        doc["photo_overview"] = photo(rec.photos[0])

    if s.found is not None:
        label = {
            "present": s.found,
            "readable": False if (s.dirty or s.torn) else s.readable,
            "confidence": s.confidence,
            "photo": photo(s.evidence[0] if s.evidence else None),
            "ladder_id": rec.inventory_number,
            "manufacturer": rec.manufacturer,
            "article_number": rec.article_number,
            "rungs": rec.rung_count,
            "length_m": rec.length_m,
            "inspection_grid_empty": s.grid_empty,
            "next_inspection_year": s.next_year,
            "next_inspection_month": s.next_month,
        }
        if s.month_candidates:
            label["next_inspection_month_candidates"] = list(s.month_candidates)
        for key in LABEL_PASS_THROUGH:
            # Not from a label the reader called unreadable (label_json_to_reading); a barcode is still taken.
            if label_extra and label_extra.get(key) is not None and (label_extra.get("readable") is not False or key == "ladder_id_barcode"):
                # The reader's confidence in ITS id says nothing about another id. When the record's id is the
                # course box ("L3", java_protocol.course_id) and the reader's id was the sticker's serial number,
                # its 0.70 for the serial made the Java rules drop "L3": the form of tour4_paul_model came out
                # as UNIDENTIFIED-1 (29 Nov).
                if key == "ladder_id_confidence" and label_extra.get("ladder_id") != label.get("ladder_id"):
                    continue
                label[key] = label_extra[key]
        doc["label"] = {k: v for k, v in label.items() if v is not None}

    detection: dict = {}
    if rec.ladder_type in TYPE_TO_JAVA:
        detection.update(ladder_type=TYPE_TO_JAVA[rec.ladder_type], ladder_type_confidence=FUSED_CONFIDENCE)
    if rec.material in MATERIAL_TO_JAVA:
        detection.update(material=MATERIAL_TO_JAVA[rec.material], material_confidence=FUSED_CONFIDENCE)
    if rec.tread_type in TREAD_TO_JAVA:
        detection.update(tread_type=TREAD_TO_JAVA[rec.tread_type], tread_type_confidence=FUSED_CONFIDENCE)
    if rec.has_wheels is not None:
        detection["has_wheels"] = rec.has_wheels
    if rec.has_accessories is not None:
        detection["has_accessories"] = rec.has_accessories
    if detection:
        doc["detection"] = detection

    placement: dict = {}
    if rec.angle.value_deg is not None:
        placement.update(angle_deg=round(rec.angle.value_deg, 2), angle_sigma_deg=rec.angle.sigma_deg)
    if rec.base_height_m is not None:
        placement.update(on_pallet=rec.base_height_m > PALLET_MIN_HEIGHT_M, ground_confidence=FUSED_CONFIDENCE)
    evidence = rec.angle.evidence[0] if rec.angle.evidence else (rec.photos[0] if rec.photos else None)
    if placement:
        p = photo(evidence)
        if p:
            placement["photo"] = p
        doc["placement"] = placement

    if rec.out_of_service_tag_confidence is not None:
        tag = {"confidence": round(float(rec.out_of_service_tag_confidence), 3)}
        p = photo(rec.out_of_service_tag_photo)
        if p:
            tag["photo"] = p
        doc["out_of_service_tag"] = tag

    items = []
    for item_id, chk in rec.items.items():
        finding = STATUS_TO_JAVA.get(chk.status)
        if finding is None:
            continue
        entry = {"id": item_id, "finding": finding}
        if chk.confidence is not None:
            entry["confidence"] = chk.confidence
        if chk.note:
            entry["remark"] = chk.note
        p = photo(chk.evidence[0] if chk.evidence else None)
        if p:
            entry["photo"] = p
        items.append(entry)
    for extra in extra_items or []:
        entry = {k: v for k, v in extra.items() if v is not None and k != "photo"}
        p = photo(extra.get("photo"))
        if p:
            entry["photo"] = p
        items.append(entry)
    if items:
        doc["items"] = items
    if notes:
        doc["perception_notes"] = [n for n in notes if n]
    return doc


def run_protocol(records: list[LadderRecord], out_dir: Path, today: dt.date, location: str = "",
                 photo_dir: Optional[Path] = None, pdf: bool = True, telegram: bool = False,
                 placeholder: Optional[Path] = None, notes: Optional[list[list[str]]] = None,
                 inspected_at: Optional[dt.datetime] = None, timeout_s: int = 900,
                 label_extras: Optional[list[Optional[dict]]] = None,
                 extra_items: Optional[list[Optional[list[dict]]]] = None) -> dict:
    """Decide all records with the Java protocol and write its outputs into out_dir.

    Changes the records in place (verdict, reasons, remarks, open_for_person, result,
    inspected_on). Returns {"exit", "csv", "results", "pdf_dir", "errors", "log"}.
    Exit codes of the Java program: 0 ok, 2 a PDF failed, 3 Telegram failed (CSV complete
    in both cases); 1 raises JavaProtocolError."""
    jar = find_jar()
    out = Path(out_dir)
    ladders_dir = out / "ladders"
    if ladders_dir.exists():
        shutil.rmtree(ladders_dir)
    ladders_dir.mkdir(parents=True)
    when = inspected_at or dt.datetime.combine(today, dt.time(12, 0)).astimezone()
    names = []
    for i, rec in enumerate(records):
        name = f"{i + 1:03d}_{_safe(rec.ladder_id)}.json"
        names.append(name)
        doc = to_ladder_json(rec, when, photo_dir, placeholder, notes[i] if notes else None,
                             label_extras[i] if label_extras else None, extra_items[i] if extra_items else None)
        (ladders_dir / name).write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    cmd = ["java", "-jar", str(jar), "--input", str(ladders_dir), "--output", str(out), "--today", today.isoformat()]
    if location:
        cmd += ["--location", location]
    if not pdf:
        cmd.append("--no-pdf")
    if telegram:
        cmd.append("--telegram")
    if not records:
        cmd.append("--allow-empty")          # no ladder found is a valid result: an empty protocol, not an error
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=os.environ.copy())
    log = out / "protocol_java.log"
    log.write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
    if proc.returncode == 1 or not (out / "results.json").is_file():
        raise JavaProtocolError(f"Java-Protokoll fehlgeschlagen (Exit {proc.returncode}), siehe {log}")

    results = json.loads((out / "results.json").read_text(encoding="utf-8"))["ladders"]
    by_file = {r["input_file"]: r for r in results}
    for rec, name in zip(records, names):
        r = by_file.get(name)
        if r is None or r["verdict"] not in VERDICTS:
            raise JavaProtocolError(f"kein Ergebnis für {name} in results.json")
        rec.verdict = r["verdict"]
        rec.reasons = [x["text"] for x in r["reasons"]]
        rec.open_for_person = [x["text"] for x in r["open_items"]]
        rec.remarks = rec.reasons + [x["text"] for x in r["open_items"]] + list(r["issues"])
        rec.result = {"OK": "ok", "NOT_OK": "discard"}.get(r["verdict"])     # PLEASE_CHECK: no box ticked
        rec.inspected_on = today.isoformat()
    errors = [line for line in proc.stderr.splitlines() if line.strip()]
    return {"exit": proc.returncode, "csv": out / "protocol.csv", "results": out / "results.json",
            "pdf_dir": out / "pdf", "errors": errors, "log": log}


def verdicts(records: list[LadderRecord], workdir: Path, today: dt.date) -> list[str]:
    """Only the verdicts (no PDF, no Telegram), e.g. for the simulator's ground truth. Evidence
    without a file ("truth") points to a placeholder picture, so that a perfect observation counts."""
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    placeholder = work / "truth_evidence.png"
    if not placeholder.is_file():
        # 1x1 white PNG
        placeholder.write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c4944415408d763f8ffff3f0005fe02fe"
            "a7d6a4f90000000049454e44ae426082"))
    copies = [LadderRecord.from_dict(json.loads(r.to_json())) for r in records]
    run_protocol(copies, work, today, pdf=False, placeholder=placeholder)
    return [c.verdict for c in copies]


# ---------------------------------------------------------------------------- label reader

COURSE_ID = re.compile(r"\bL\s?(\d{1,2})\b")


def course_id(label_text: Optional[str]) -> Optional[str]:
    """The course's ladder id (the box "L3" at the top right of the course label) in the Java
    reader's own transcription (label_reading.label_text), if exactly one such id is in it.

    The reader has no field for the box: its ladder_id is the serial or internal number. Its
    prompt is not changed; the transcription it already returns is searched. Measured on eight
    phone photos (29 Nov): right on 4 of 8 upright crops and 3 of 8 whole photos, never wrong,
    otherwise empty. Fails when: the header is not transcribed (label far away), or the text
    holds another "L<number>" (then two ids are found and none is used)."""
    found = {f"L{m}" for m in COURSE_ID.findall(label_text or "")}
    return found.pop() if len(found) == 1 else None


def label_json_to_reading(label: dict, photo: str):
    """The "label" block written by the Java label command -> the patrol's LabelReading."""
    from .patrol import LabelReading
    readable = label.get("readable")
    # When the reader itself says "not readable", what it still wrote down is a guess and does not go
    # into the form. Measured on five label crops from the robot's bags (29 Nov): with readable = true
    # the manufacturer was right 3 of 3 times; with readable = false it was right once, wrong once
    # ("Munk" on a HACA label of 275 x 46 px) and could not be checked once. A barcode is not a guess.
    read = label if readable is not False else {"ladder_id_barcode": label.get("ladder_id_barcode")}
    sticker = Sticker(
        found=label.get("present"),
        readable=readable,
        next_month=read.get("next_inspection_month"),
        next_year=read.get("next_inspection_year"),
        grid_empty=read.get("inspection_grid_empty"),
        confidence=label.get("confidence"),
        evidence=[photo],
        month_candidates=list(read.get("next_inspection_month_candidates") or []),
    )
    # The reader gives its own confidence for the id. Under ID_MIN_CONFIDENCE the id is not written into
    # the form: of 11 stored readings with an id (29 Nov; 10 from phone photos, 1 from a robot frame) the
    # 10 with 0.88 or more were right and the one with 0.70 was wrong ("LE454354" for LE534306).
    id_confidence = read.get("ladder_id_confidence")
    read_id = read.get("ladder_id") if id_confidence is None or id_confidence >= ID_MIN_CONFIDENCE else None
    ladder_id = read.get("ladder_id_barcode") or read_id
    return LabelReading(
        sticker=sticker,
        inventory_number=ladder_id,
        manufacturer=read.get("manufacturer"),
        article_number=read.get("article_number"),
        ladder_type=JAVA_TO_TYPE.get(read.get("ladder_type")),
        material=JAVA_TO_MATERIAL.get(read.get("material")),
        rung_count=read.get("rungs"),
        length_m=read.get("length_m"),
        note="",                      # a note would become a perception doubt (PLEASE_CHECK)
    )


class JavaLabelReader:
    """The patrol's LabelReader with the Java label command behind `read`.

    `locate` (where labels are in a frame) is delegated: in simulation to the stand-in, on the
    robot to whatever finds labels. Each `read` saves the frame and runs
    `java -jar ... label` on it (OpenAI, needs OPENAI_API_KEY; about 30 s and some cents)."""

    def __init__(self, locate_from, workdir: Path, runs: int = 3, model: Optional[str] = None,
                 learned: Optional[Path] = None, max_reads: int = 30, timeout_s: int = 300):
        self.locate_from = locate_from
        self.work = Path(workdir)
        self.work.mkdir(parents=True, exist_ok=True)
        self.runs = runs
        self.model = model
        self.learned = learned or self.work / "learned_ladders.json"   # never into the repository
        self.max_reads = max_reads
        self.timeout_s = timeout_s
        self.calls = 0
        self.errors: list[str] = []

    def locate(self, obs):
        return self.locate_from.locate(obs)

    def read(self, obs):
        import cv2
        if self.calls >= self.max_reads:
            self.errors.append(f"{obs.name}: Kostenschutz ({self.max_reads} Plakettenfotos) erreicht, nicht gelesen")
            return None
        self.calls += 1
        jar = find_jar()
        photo = self.work / f"label_{self.calls:03d}_{_safe(obs.name)}.jpg"
        cv2.imwrite(str(photo), cv2.cvtColor(obs.colour, cv2.COLOR_RGB2BGR))
        out = self.work / f"label_{self.calls:03d}"
        cmd = ["java", "-jar", str(jar), "label", "--photos", str(photo), "--output", str(out),
               "--runs", str(self.runs)]
        if self.model:
            cmd += ["--model", self.model]
        cmd += ["--learned", str(self.learned)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s, env=os.environ.copy())
        (out.parent / f"{out.name}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        files = sorted(out.glob("*.json")) if out.is_dir() else []
        if proc.returncode == 1 or not files:
            self.errors.append(f"{obs.name}: Plakette nicht gelesen (Exit {proc.returncode})")
            return None
        label = json.loads(files[0].read_text(encoding="utf-8")).get("label", {})
        return label_json_to_reading(label, str(photo))
