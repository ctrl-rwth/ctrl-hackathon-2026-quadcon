"""nesseler's checklist as data: every field and sub-item of the form, and the rules about them.

Source: "Kontrollblatt / Checkliste zur Überprüfung von Leitern und Tritten (Muster)", three
pages, BGI 694 template. Item ids and the type filter follow the team's Java protocol
(Team-QuadCon, `quadcon.protocol.model.CheckItem` and `rules.ApplicabilityRules`, by Paul Gerber)
so that both code bases name the same thing the same way.

This module holds what the patrol needs to fill a record item by item:

  APPLIES        which items apply to which ladder (type, material, equipment)
  ROBOT_CANNOT   items a camera cannot judge: always "not assessed", never "ok"

The verdict, section 8 of the form and the PDF come from the Java protocol (protocol/,
via ssp/java_protocol.py): there is only one rule set.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# --- page 1: Aufstiegsart and Werkstoff -------------------------------------------------------
# key -> German name on the form. "leaning" and "step" keep their old keys (older records).
LADDER_TYPES = {
    "leaning": "Anlegeleiter",
    "multipurpose": "Mehrzweckleiter",
    "extension": "Schiebeleiter",
    "platform": "Podestleiter",
    "rope": "Seilzugleiter",
    "sectional": "Steckleiter",
    "step": "Stehleiter",
    "stool": "Tritt",
    "other": "Sonstige",
}
MATERIALS = {
    "aluminium": "Aluminium",
    "steel": "Stahl",
    "plastic": "Kunststoff",
    "stainless": "Edelstahl",
    "wood": "Holz",
}

# Fields of page 1 that only a person can fill.
PERSON_FIELDS = {
    "purchase_date": "Datum der Anschaffung",
    "retirement_date": "Datum der Aussonderung",
    "inspector_name": "Name des Sachkundigen/Beauftragten",
}

# --- pages 2-3: criteria ----------------------------------------------------------------------
GROUPS = {   # group key -> (number, German heading)
    "rails": ("1", "Holme"),
    "rungs": ("2", "Sprossen/Stufen/Plattform"),
    "spreader": ("3", "Spreizsicherung"),
    "fittings": ("4", "Beschlagteile"),
    "feet": ("5", "Leiter-/Trittfüße/Rollen"),
    "accessories": ("6", "Zubehör"),
    "marking": ("7", "Kennzeichnung"),
}

# When an item applies.
ALWAYS = "always"
WOOD_ONLY = "wood_only"                # 1.5
SPREADER_TYPES = "spreader_types"      # 3.x
FITTINGS_TYPES = "fittings_types"      # 4.x
WHEELED_ONLY = "wheeled_only"          # 5.3
ACCESSORIES_ONLY = "accessories_only"  # 6.1

# Applicability answers.
APPLICABLE = "applicable"
NOT_APPLICABLE = "not_applicable"
UNKNOWN = "unknown"                    # not enough known about the ladder: the item stays open

_HAS_SPREADER = frozenset({"step", "platform", "multipurpose"})
_NO_FITTINGS = frozenset({"leaning"})  # one-piece leaning ladders have no hinges, locks or hooks


@dataclass(frozen=True)
class Item:
    id: str
    number: str          # as printed in our documents: "1.1" ... "7.1"
    group: str
    german: str          # text of the row on the form
    english: str
    hard: bool           # True: a defect here makes the ladder unusable (section 8: "sofort aussondern")
    applies: str
    robot_can_assess: bool = True


ITEMS: tuple[Item, ...] = (
    Item("RAILS_DEFORMATION", "1.1", "rails", "Verformung", "Rails: deformation", True, ALWAYS),
    Item("RAILS_DAMAGE", "1.2", "rails", "Beschädigung (z.B. Risse)", "Rails: damage, e.g. cracks", True, ALWAYS),
    Item("RAILS_SHARP_EDGES", "1.3", "rails", "Scharfe Kanten, Splitter, Grat", "Rails: sharp edges, splinters, burrs", False, ALWAYS),
    Item("RAILS_WEAR", "1.4", "rails", "Abnutzung", "Rails: wear", False, ALWAYS),
    Item("RAILS_WOOD_PROTECTION", "1.5", "rails", "Schutzbehandlung (bei Holz)", "Rails: protective coating (wood only)", False, WOOD_ONLY),
    Item("RUNGS_DEFORMATION", "2.1", "rungs", "Verformung", "Rungs/steps/platform: deformation", True, ALWAYS),
    Item("RUNGS_DAMAGE", "2.2", "rungs", "Beschädigung", "Rungs/steps/platform: damage or missing", True, ALWAYS),
    Item("RUNGS_SHARP_EDGES", "2.3", "rungs", "Scharfe Kanten, Splitter, Grat", "Rungs/steps: sharp edges, splinters, burrs", False, ALWAYS),
    Item("RUNGS_RAIL_JOINT", "2.4", "rungs", "Verbindung zum Holm (z.B. Bördelung, Schraub-/Niet-Verbindung, Schweißnaht)", "Rungs/steps: joint to the rail", True, ALWAYS),
    Item("RUNGS_WEAR", "2.5", "rungs", "Abnutzung (z.B. Trittfläche, Plattformauflage)", "Rungs/steps: wear", False, ALWAYS),
    Item("SPREADER_COMPLETE", "3.1", "spreader", "Vollständigkeit/Befestigung", "Spreader belt or chain: missing, detached, or visibly hanging loose with the ladder open", True, SPREADER_TYPES),
    Item("SPREADER_FUNCTION", "3.2", "spreader", "Funktionsfähigkeit", "Spreader: works", True, SPREADER_TYPES, robot_can_assess=False),
    Item("SPREADER_DAMAGE", "3.3", "spreader", "Beschädigung", "Spreader belt or chain: torn or frayed", True, SPREADER_TYPES),
    Item("FITTINGS_DAMAGE_CORROSION", "4.1", "fittings", "Beschädigung/Korrosion", "Fittings: damage or corrosion", True, FITTINGS_TYPES),
    Item("FITTINGS_COMPLETE", "4.2", "fittings", "Vollständigkeit/Befestigung", "Fittings: complete and fastened", True, FITTINGS_TYPES),
    Item("FITTINGS_FUNCTION", "4.3", "fittings", "Funktionsfähigkeit", "Fittings: work", True, FITTINGS_TYPES, robot_can_assess=False),
    Item("FITTINGS_WEAR", "4.4", "fittings", "Abnutzung", "Fittings: wear", False, FITTINGS_TYPES),
    Item("FITTINGS_LUBRICATION", "4.5", "fittings", "Schmierung (mechanische Teile)", "Fittings: lubrication", False, FITTINGS_TYPES, robot_can_assess=False),
    Item("FEET_COMPLETE", "5.1", "feet", "Vollständigkeit/Befestigung", "Feet/rollers: complete and fastened", True, ALWAYS),
    Item("FEET_WEAR_DAMAGE", "5.2", "feet", "Abnutzung/Beschädigung", "Feet/rollers: wear or damage", False, ALWAYS),
    Item("FEET_FUNCTION", "5.3", "feet", "Funktionsfähigkeit", "Feet/rollers: work", True, WHEELED_ONLY, robot_can_assess=False),
    Item("ACCESSORIES_COMPLETE", "6.1", "accessories", "Vollständigkeit/Befestigung", "Accessories: complete and fastened", False, ACCESSORIES_ONLY),
    Item("MARKING_INSTRUCTIONS", "7.1", "marking", "Betriebsanleitung (z.B. Piktogramm)", "Marking: user instructions / pictograms present", False, ALWAYS),
)
ITEM_BY_ID = {i.id: i for i in ITEMS}
ROBOT_CANNOT = frozenset(i.id for i in ITEMS if not i.robot_can_assess)
NOT_ASSESSABLE_NOTE = "not assessable by robot"

def applicability(item: Item, ladder_type: Optional[str], material: Optional[str],
                  has_wheels: Optional[bool] = None, has_accessories: Optional[bool] = None) -> str:
    """Does this item apply to this ladder? Only positive knowledge removes an item: when the
    type, material or equipment is not known the answer is UNKNOWN, never NOT_APPLICABLE."""
    type_known = ladder_type in LADDER_TYPES and ladder_type != "other"
    if item.applies == ALWAYS:
        return APPLICABLE
    if item.applies == WOOD_ONLY:
        if material not in MATERIALS:
            return UNKNOWN
        return APPLICABLE if material == "wood" else NOT_APPLICABLE
    if item.applies == SPREADER_TYPES:
        if not type_known:
            return UNKNOWN
        return APPLICABLE if ladder_type in _HAS_SPREADER else NOT_APPLICABLE
    if item.applies == FITTINGS_TYPES:
        if not type_known:
            return UNKNOWN
        return NOT_APPLICABLE if ladder_type in _NO_FITTINGS else APPLICABLE
    flag = has_wheels if item.applies == WHEELED_ONLY else has_accessories
    if flag is None:
        return UNKNOWN
    return APPLICABLE if flag else NOT_APPLICABLE
