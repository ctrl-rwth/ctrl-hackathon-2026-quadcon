"""The one data contract of the project: a LadderRecord.

Every module either fills part of a record (detector, label reader, geometry)
or consumes it (decide, protocol, notifier). Field names follow nesseler's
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
STATUSES = (OK, DEFECT, UNCERTAIN, NOT_ASSESSED)

# Ladder types (checklist page 1, "Aufstiegsart"), reduced to what the course has.
LEANING = "leaning"   # Anlegeleiter
STEP = "step"         # Stehleiter
UNKNOWN = "unknown"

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

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {self.status!r}")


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
    # Filled by decide()
    verdict: Optional[str] = None
    reasons: list[str] = field(default_factory=list)
    photos: list[str] = field(default_factory=list)       # overview photos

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
        if d.get("position_map") is not None:
            d["position_map"] = tuple(d["position_map"])
        return LadderRecord(**d)


def load_records(path: str) -> list[LadderRecord]:
    with open(path, encoding="utf-8") as f:
        return [LadderRecord.from_dict(x) for x in json.load(f)]


def save_records(records: list[LadderRecord], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in records], f, indent=2, ensure_ascii=False)
