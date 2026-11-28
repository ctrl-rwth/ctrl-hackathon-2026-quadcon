"""The one data contract of the project: a LadderRecord.

Every module either fills part of a record (detector, label reader, geometry)
or consumes it (ssp/java_protocol.py hands it to the Java protocol, which decides). Field names follow nesseler's
checklist "Kontrollblatt / Checkliste zur Überprüfung von Leitern und Tritten".

Nothing here depends on ROS, so it runs on any laptop.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Optional

# Status of one checked item.
OK = "ok"                      # observed, no problem
DEFECT = "defect"              # observed, problem
UNCERTAIN = "uncertain"        # looked at it, could not tell
NOT_ASSESSED = "not_assessed"  # the robot did not or cannot look at it
NOT_APPLICABLE = "not_applicable"  # the item does not exist on this kind of ladder
STATUSES = (OK, DEFECT, UNCERTAIN, NOT_ASSESSED, NOT_APPLICABLE)

# Where a result comes from.
SOURCES = ("vlm", "geometry", "label", "none")

# Ladder types (checklist page 1, "Aufstiegsart"). All nine are in checklist.LADDER_TYPES;
# these three names are kept because older code and records use them.
LEANING = "leaning"   # Anlegeleiter
STEP = "step"         # Stehleiter
UNKNOWN = "unknown"

# How a ladder is set up when the robot sees it.
SETUP_LEANING = "leaning"     # against a wall: the angle matters
SETUP_STANDING = "standing"   # free-standing on its own legs

# Checklist criteria 1-7 (pages 2-3). Key -> (German, English).
CRITERIA = {
    "rails": ("Holme", "Rails: bent, damaged, sharp edges, worn"),
    "rungs": ("Sprossen/Stufen/Plattform", "Rungs/steps/platform: bent, damaged, joint to rail, worn"),
    "spreader": ("Spreizsicherung", "Spreader: complete and fixed, works, damaged"),
    "fittings": ("Beschlagteile", "Fittings: damaged/rusty, complete, works, worn, greased"),
    "feet": ("Leiter-/Trittfüße/Rollen", "Feet/rollers: complete, worn/damaged, works"),
    "accessories": ("Zubehör", "Accessories: complete and fixed"),
    "marking": ("Kennzeichnung", "Marking: instructions/pictograms present"),
}


@dataclass
class Check:
    """Result for one item, always with the evidence that supports it."""
    status: str = NOT_ASSESSED
    note: str = ""
    confidence: Optional[float] = None       # 0..1 where the source provides one
    evidence: list[str] = field(default_factory=list)  # photo file names
    source: str = "none"                     # one of SOURCES

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {self.status!r}")
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, got {self.source!r}")


@dataclass
class Sticker:
    """Inspection sticker / grid on the label ("Nächste Prüfung: siehe Prüfplakette")."""
    found: Optional[bool] = None             # None = label was never seen close enough
    readable: Optional[bool] = None
    next_month: Optional[int] = None         # 1..12
    next_year: Optional[int] = None          # four digits
    grid_empty: Optional[bool] = None        # printed month grid without any mark
    dirty: Optional[bool] = None
    confidence: Optional[float] = None
    evidence: list[str] = field(default_factory=list)
    torn: Optional[bool] = None              # part of the label is missing
    month_candidates: list[int] = field(default_factory=list)   # all marked months if the marking is ambiguous


@dataclass
class Angle:
    """Leaning angle to the horizontal, from geometry (never from a VLM)."""
    value_deg: Optional[float] = None
    sigma_deg: Optional[float] = None
    n_points: int = 0
    view: str = ""                           # "front", "oblique", "side"
    evidence: list[str] = field(default_factory=list)


@dataclass
class LadderRecord:
    ladder_id: str
    # Page 1 of the checklist
    inventory_number: Optional[str] = None
    ladder_type: str = UNKNOWN
    material: Optional[str] = None
    rung_count: Optional[int] = None
    manufacturer: Optional[str] = None
    # Where and when
    position_map: Optional[tuple[float, float]] = None   # metres, map frame
    first_seen: Optional[str] = None                     # ISO 8601
    last_seen: Optional[str] = None
    # Checks
    sticker: Sticker = field(default_factory=Sticker)
    criteria: dict[str, Check] = field(default_factory=lambda: {k: Check() for k in CRITERIA})
    angle: Angle = field(default_factory=Angle)
    base_height_m: Optional[float] = None    # height of the ladder feet above the floor
    # Filled from the Java protocol's results.json (ssp/java_protocol.py)
    verdict: Optional[str] = None
    reasons: list[str] = field(default_factory=list)
    photos: list[str] = field(default_factory=list)       # overview photos
    # --- added for the full checklist; every field has a default, so older JSON still loads ---
    # Page 1
    location: Optional[str] = None                        # Standort/Abteilung
    length_m: Optional[float] = None                      # Leiterlänge
    shortened_to_m: Optional[float] = None                # Leiter gekürzt auf
    article_number: Optional[str] = None                  # Artikel-/Typ-Nummer
    purchase_date: Optional[str] = None                   # person only
    retirement_date: Optional[str] = None                 # person only
    inspector_name: Optional[str] = None                  # person only
    # What decides which items apply
    tread_type: Optional[str] = None                      # "rungs" | "steps"
    has_wheels: Optional[bool] = None
    has_accessories: Optional[bool] = None
    setup: Optional[str] = None                           # SETUP_LEANING | SETUP_STANDING
    # Pages 2-3: one Check per sub-item, keyed by checklist.ITEMS ids ("RAILS_DEFORMATION", ...).
    # Empty = an older, group-level record: the protocol then knows no item (never OK).
    items: dict[str, Check] = field(default_factory=dict)
    # "Do not use" tag (ssp/tag_detector.py, item A1 of the Java protocol). None = not looked for.
    # confidence: highest score of a tag box on the ladder's photo, 0.0 = looked, no box at all.
    out_of_service_tag_confidence: Optional[float] = None
    out_of_service_tag_photo: Optional[str] = None       # photo file with the boxes drawn
    # Section 8, filled from the Java protocol's result
    result: Optional[str] = None                          # "ok" | "discard" | None (PLEASE_CHECK: no box ticked)
    remarks: list[str] = field(default_factory=list)      # Bemerkungen
    inspected_on: Optional[str] = None                    # Leiter überprüft Datum, ISO date
    open_for_person: list[str] = field(default_factory=list)   # what a person still has to fill in or look at

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @staticmethod
    def from_dict(d: dict) -> "LadderRecord":
        d = dict(d)
        d["sticker"] = Sticker(**d.get("sticker", {}))
        d["angle"] = Angle(**d.get("angle", {}))
        crit = {k: Check() for k in CRITERIA}
        for k, v in d.get("criteria", {}).items():
            crit[k] = Check(**v)
        d["criteria"] = crit
        d["items"] = {k: Check(**v) for k, v in d.get("items", {}).items()}
        if d.get("position_map") is not None:
            d["position_map"] = tuple(d["position_map"])
        return LadderRecord(**d)


def load_records(path: str) -> list[LadderRecord]:
    with open(path, encoding="utf-8") as f:
        return [LadderRecord.from_dict(x) for x in json.load(f)]


def save_records(records: list[LadderRecord], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in records], f, indent=2, ensure_ascii=False)
