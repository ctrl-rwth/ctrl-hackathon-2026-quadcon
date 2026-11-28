"""Site observations beyond ladders: what a camera can see of nesseler's checklist
"Erste Hilfe und Brandschutz" (Dokument 6.4, 5 pages).

Only the items a camera can observe are in ITEMS. Everything else on that checklist is listed
in PERSON_ITEMS and reported as "to be completed by a person": the robot cannot know whether
enough first aiders are named or whether a hot-work permit exists.

Same rule as for ladders: an item is "fine" only if it was seen, judged fine with enough
confidence and has a frame as evidence. "Not seen" and "uncertain" never become "fine".

The vision-language model is injected as `ask(prompt, image_paths) -> str` (any provider), so
this module runs and is tested without one. No real provider is wired in yet: in simulation the
stand-in sim/fixtures.MockSiteObserver answers.

Urgent observations (flames or smoke, a person lying on the floor, water on the floor near
electrical equipment) are kept apart from the routine items: they are reported at once, and
because a false alarm costs trust, only with high confidence.

People: the model is told to report only that someone is present. No description of a person
is asked for or stored (see ssp/privacy.py for the blurring of evidence frames).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from typing import Callable

from .record import Sticker

AskFn = Callable[[str, list[str]], str]

FINE, PROBLEM, CHECK = "fine", "problem", "please_check"       # outcome per item for the report
SEEN_OK, SEEN_PROBLEM, NOT_SEEN, UNCERTAIN = "ok", "problem", "not_seen", "uncertain"   # what the model may answer
ANSWERS = (SEEN_OK, SEEN_PROBLEM, NOT_SEEN, UNCERTAIN)
MIN_CONFIDENCE = 0.7           # as for ladders. CONFIRM
URGENT_MIN_CONFIDENCE = 0.85   # an alarm that is wrong costs trust. CONFIRM
PROBLEM_MIN_BATCHES = 2        # a problem is reported as one only if two batches of frames show it. CONFIRM


@dataclass(frozen=True)
class Item:
    id: str
    german: str          # the checklist's own wording
    question: str        # what the model is asked, as a statement that should be true
    present_once: bool   # True: seeing it fine once settles it (a fire extinguisher exists)


ITEMS: tuple[Item, ...] = (
    Item("EXTINGUISHER_PRESENT", "Feuerlöscheinrichtungen/Feuerlöscher sind für die Baustelle festgelegt und vorhanden.",
         "A fire extinguisher is present.", True),
    Item("EXTINGUISHER_INSPECTION", "Die Prüffrist der Feuerlöscher/Feuerlöscheinrichtungen ist nicht abgelaufen.",
         "The inspection sticker on the fire extinguisher is not expired.", False),
    Item("EXTINGUISHER_ACCESS", "Der Zugang zu den Löschgeräten muss freigehalten werden.",
         "Nothing stands in front of the fire extinguisher; it can be reached.", False),
    Item("ESCAPE_ROUTES_MARKED", "Flucht- und Rettungswege sind gekennzeichnet.",
         "Escape routes and exits are marked with signs.", True),
    Item("ESCAPE_ROUTES_FREE", "Flucht- und Rettungswege sind freigehalten. Notausgänge dürfen nicht versperrt werden.",
         "Escape routes and exits are free of obstacles.", False),
    Item("FIRST_AID_KIT", "Erste-Hilfe-Material (Verbandkasten) ist vorhanden.", "A first-aid kit is present.", True),
    Item("FIRST_AID_NOTICE", "Aushang Anleitung zur Ersten Hilfe ist ausgehängt und ausgefüllt.",
         "A first-aid notice is posted.", True),
    Item("NO_WASTE_ACCUMULATION", "Die Anhäufung von Abfallstoffen und leicht brennbaren Stoffen ist zu vermeiden.",
         "There is no pile of waste or easily flammable material.", False),
    Item("GAS_BOTTLES", "Flüssiggasflaschen und andere leicht entflammbare Stoffe lagern nicht in Unterkünften.",
         "No gas bottles are stored here; any gas bottle in view stands secured and outside rooms where people stay.", False),
    Item("FIRE_DOORS", "Alle Feuerschutztüren sind geschlossen zu halten. Türen dürfen nicht blockiert werden.",
         "Fire doors are closed and not wedged open or blocked.", False),
)
ITEM_BY_ID = {i.id: i for i in ITEMS}

# On the same checklist, not observable by a camera: reported as open for a person.
PERSON_ITEMS: tuple[str, ...] = (
    "Ersthelferinnen und Ersthelfer in ausreichender Anzahl sind vorhanden.",
    "Die Namen der Ersthelferinnen und Ersthelfer sind bekannt gemacht.",
    "Ein elektronisches Verbandbuch wird geführt.",
    "Die Namen nahegelegener Durchgangsärztinnen und Durchgangsärzte sind bekannt.",
    "Flucht- und Rettungsplan ist erstellt und bekannt gemacht.",
    "Notbeleuchtung ist vorhanden (ob sie funktioniert, sieht die Kamera nicht).",
    "Meldeeinrichtungen sind vorhanden.",
    "Sanitätsraum und Betriebssanitäter (ab 50 bzw. 100 Beschäftigten).",
    "Abstimmung mit Feuerwehr und Rettungsdienst hat stattgefunden.",
    "Anfahrtswege/Zugänge für Rettungsdienste sind geschaffen und unterhalten.",
    "Rettungsgeräte, Höhenrettung, Lotsen, Treffpunkt, Rettungsübungen.",
    "Einweisung aller Mitarbeiter in die Rettungskette ist erfolgt.",
    "Schriftliche Erlaubnis für Feuer-, Schweiß- und Schneidarbeiten liegt vor.",
    "Brandschutzordnung, Absprachen mit Brandschutzbeauftragten, Brandschutzhelfer benannt.",
    "Haltbarkeit des Erste-Hilfe-Materials.",
)

URGENT_KINDS = {
    "flames_or_smoke": "visible flames or smoke",
    "person_on_floor": "a person lying on the floor",
    "water_near_electrics": "water on the floor near electrical equipment",
}


@dataclass
class ItemAnswer:
    item_id: str
    status: str                  # one of ANSWERS
    note: str = ""
    frame: str | None = None     # name of the frame used as evidence
    confidence: float | None = None


@dataclass
class Urgent:
    kind: str
    note: str
    frame: str
    confidence: float


@dataclass
class BatchResult:
    answers: list[ItemAnswer] = field(default_factory=list)
    urgent: list[Urgent] = field(default_factory=list)
    person_present: bool = False
    problems: list[str] = field(default_factory=list)       # what was wrong with the model's answer


def prompt(n_frames: int) -> str:
    items = "\n".join(f'  "{i.id}": {i.question}' for i in ITEMS)
    urgent = "\n".join(f'  "{k}": {v}' for k, v in URGENT_KINDS.items())
    return f"""You are looking at {n_frames} photos taken by a robot walking through a construction site, numbered 0 to {n_frames - 1} in the order given.

For each statement below say what the photos show:
{items}

Answer with one JSON object and nothing else:
{{
  "items": [{{"id": "<one of the ids above>", "status": "ok" | "problem" | "not_seen" | "uncertain", "note": "<at most 15 words>", "frame": <number of the photo that shows it, or null>, "confidence": <0..1>}}],
  "urgent": [{{"kind": "<one of the kinds below>", "note": "<at most 15 words>", "frame": <number>, "confidence": <0..1>}}],
  "person_present": true | false
}}

Rules:
- "ok": the statement is true and a photo shows it. "problem": a photo shows that it is not true. "not_seen": nothing in the photos is about it. "uncertain": something is visible but you cannot tell.
- Do not guess. If you are not sure, answer "uncertain" or "not_seen". An absent object is "not_seen", not "problem", unless a photo shows the place where it must be and it is not there.
- Give every id exactly once.
- "urgent" is for these only, and only if you clearly see them; otherwise leave the list empty:
{urgent}
- About people: say only whether a person is in any photo. Do not describe anyone.
"""


def _extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError("no JSON object in the answer")
    return json.loads(m.group(0))


def parse_answer(text: str, frame_names: list[str]) -> BatchResult:
    """Strict reading of the model's answer. Anything malformed becomes "uncertain" or is
    dropped and noted in `problems`; nothing malformed can become "ok"."""
    out = BatchResult()
    try:
        data = _extract_json(text)
    except (ValueError, json.JSONDecodeError) as e:
        out.problems.append(f"answer not readable: {e}")
        out.answers = [ItemAnswer(i.id, UNCERTAIN, "model answer not readable") for i in ITEMS]
        return out

    def frame_of(v) -> str | None:
        return frame_names[v] if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(frame_names) else None

    def conf_of(v) -> float | None:
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= float(v) <= 1.0 else None

    seen: dict[str, ItemAnswer] = {}
    for entry in data.get("items") or []:
        if not isinstance(entry, dict) or entry.get("id") not in ITEM_BY_ID:
            out.problems.append(f"unknown item ignored: {str(entry)[:60]}")
            continue
        status = entry.get("status")
        a = ItemAnswer(entry["id"], status if status in ANSWERS else UNCERTAIN, str(entry.get("note") or "")[:160],
                       frame_of(entry.get("frame")), conf_of(entry.get("confidence")))
        if status not in ANSWERS:
            out.problems.append(f"{a.item_id}: status {status!r} not understood")
        if a.status in (SEEN_OK, SEEN_PROBLEM) and a.frame is None:
            out.problems.append(f"{a.item_id}: {a.status} without a frame as evidence")
            a.status = UNCERTAIN
        if a.item_id in seen:
            out.problems.append(f"{a.item_id}: answered twice")
            a = ItemAnswer(a.item_id, UNCERTAIN, "contradicting answers")
        seen[a.item_id] = a
    out.answers = [seen.get(i.id) or ItemAnswer(i.id, UNCERTAIN, "no answer from the model") for i in ITEMS]
    for entry in data.get("urgent") or []:
        if isinstance(entry, dict) and entry.get("kind") in URGENT_KINDS and frame_of(entry.get("frame")) and conf_of(entry.get("confidence")) is not None:
            out.urgent.append(Urgent(entry["kind"], str(entry.get("note") or "")[:160], frame_of(entry["frame"]), conf_of(entry["confidence"])))
        else:
            out.problems.append(f"urgent entry ignored: {str(entry)[:60]}")
    out.person_present = data.get("person_present") is True
    return out


def observe_batch(image_paths: list[str], frame_names: list[str], ask: AskFn) -> BatchResult:
    """One model call for a batch of frames."""
    return parse_answer(ask(prompt(len(image_paths)), image_paths), frame_names)


@dataclass
class ItemOutcome:
    item: Item
    outcome: str                 # FINE | PROBLEM | CHECK
    note: str
    evidence: list[str]
    confidence: float | None


@dataclass
class SiteObservations:
    outcomes: list[ItemOutcome]
    urgent: list[Urgent]
    person_seen: bool
    open_for_person: tuple[str, ...] = PERSON_ITEMS
    model_problems: list[str] = field(default_factory=list)


def summarise(batches: list[BatchResult], min_confidence: float = MIN_CONFIDENCE,
              urgent_min_confidence: float = URGENT_MIN_CONFIDENCE) -> SiteObservations:
    """All batches of a patrol -> one outcome per item.

    problem   at least two batches show it with confidence. A patrol asks the model dozens of
              times; one wrong "problem" among them must not decide. A problem seen once is
              reported as "please check" with its photo, never as fine.
    fine      no problem anywhere, and: for "present once" items one confident sighting; for the
              others every batch that saw anything saw it fine, with confidence
    check     everything else: never seen, uncertain, low confidence, or a problem seen once"""
    outcomes = []
    for item in ITEMS:
        answers = [a for b in batches for a in b.answers if a.item_id == item.id]
        confident = lambda a: a.confidence is not None and a.confidence >= min_confidence and a.frame is not None
        problems = [a for a in answers if a.status == SEEN_PROBLEM and confident(a)]
        weak_problems = [a for a in answers if a.status == SEEN_PROBLEM and not confident(a)]
        oks = [a for a in answers if a.status == SEEN_OK and confident(a)]
        unsure = [a for a in answers if a.status == UNCERTAIN or (a.status == SEEN_OK and not confident(a))]
        if len(problems) >= PROBLEM_MIN_BATCHES:
            worst = max(problems, key=lambda a: a.confidence)
            outcomes.append(ItemOutcome(item, PROBLEM, worst.note, [a.frame for a in problems][:3], worst.confidence))
        elif problems:
            outcomes.append(ItemOutcome(item, CHECK, f"problem reported once: {problems[0].note}", [problems[0].frame], None))
        elif oks and not weak_problems and (item.present_once or not unsure):
            best = min(oks, key=lambda a: a.confidence)
            outcomes.append(ItemOutcome(item, FINE, best.note, [a.frame for a in oks][:3], best.confidence))
        else:
            why = ("possible problem, not sure" if weak_problems else "seen, but not clearly" if unsure or oks else "not seen on this patrol")
            frames = [a.frame for a in (weak_problems + unsure + oks) if a.frame][:3]
            outcomes.append(ItemOutcome(item, CHECK, why, frames, None))
    urgent = [u for b in batches for u in b.urgent if u.confidence >= urgent_min_confidence]
    return SiteObservations(outcomes, urgent, any(b.person_present for b in batches),
                            model_problems=[p for b in batches for p in b.problems])


# Below this confidence a sticker reading is treated as uncertain (as before for the ladders). CONFIRM
STICKER_MIN_CONFIDENCE = 0.7


def _sticker_state(s: Sticker, today: dt.date) -> tuple[list[str], list[str]]:
    """(problems, doubts) of an inspection sticker. Overdue is a problem; anything not clearly
    readable is a doubt. Ladders are judged by the Java protocol; this is for site objects only."""
    bad: list[str] = []
    doubt: list[str] = []
    if s.found is None:
        doubt.append("inspection sticker not seen")
    elif s.found is False:
        doubt.append("no inspection sticker found")
    elif s.dirty:
        doubt.append("sticker dirty")
    elif s.grid_empty:
        doubt.append("inspection grid is empty")
    elif not s.readable or s.next_month is None or s.next_year is None:
        doubt.append("sticker torn, inspection date missing" if s.torn else "inspection sticker not readable")
    elif s.confidence is not None and s.confidence < STICKER_MIN_CONFIDENCE:
        doubt.append(f"sticker reading has low confidence ({s.confidence:.2f})")
    elif not (1 <= s.next_month <= 12):
        doubt.append(f"sticker month out of range ({s.next_month})")
    elif (s.next_year, s.next_month) < (today.year, today.month):
        bad.append(f"inspection overdue (next inspection was {s.next_month:02d}/{s.next_year})")
    return bad, doubt


def extinguisher_inspection(sticker: Sticker, today: dt.date, photo: str) -> ItemAnswer:
    """The extinguisher's inspection sticker: overdue = problem, unreadable = check."""
    bad, doubt = _sticker_state(sticker, today)
    if bad:
        return ItemAnswer("EXTINGUISHER_INSPECTION", SEEN_PROBLEM, bad[0], photo, sticker.confidence or 1.0)
    if doubt:
        return ItemAnswer("EXTINGUISHER_INSPECTION", UNCERTAIN, doubt[0], photo, sticker.confidence)
    return ItemAnswer("EXTINGUISHER_INSPECTION", SEEN_OK, f"next inspection {sticker.next_month:02d}/{sticker.next_year}",
                      photo, sticker.confidence if sticker.confidence is not None else 0.0)
