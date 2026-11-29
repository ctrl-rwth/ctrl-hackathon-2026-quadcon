"""The question we send to the visual checker: the team's prompt plus "dirty is not defective".

The team's prompt (ssp/visual_model.py, from their main.py) is not edited. This module adds
one section to it and sends that instead. What the section changes, and why:

1. It names what a defect is on a construction ladder (bent, cracked, broken, missing part,
   missing foot cap, loose or missing spreader strap, a makeshift repair) and what is not
   (dried paint, plaster, dust, scratches, stickers and marking tape lying flat).
   Reason: the checker reported paint and dust as findings on ladders that are sound.
2. NO_CONTAMINATION becomes DEFECT only for something a hand or shoe slips on (oil, grease, wet
   paint). The team's wording was "visible oil, paint or dirt".
4. One more item, OUT_OF_USE_TAG: is a "DO NOT USE" tag or block on the ladder, and what words
   can be read on it. ssp/tag_check.py finds the block by colour for free; this is the second
   opinion, and the only one that reads words.
3. For four items where the whole part is judged (rail bent, rung bent, spreader there, foot
   caps there) it forbids UNCLEAR when the part is plainly in view.
   The team's rule for fine detail (sharp edges, wear, fine cracks, joints, small fittings:
   an overview cannot give OK) is kept word for word.

Measured on 29 Nov (tools/prompt_compare.py, 8 phone photos, PROGRESS.md item 5): version 2 of
the section removed all 5 false "contamination" defects, and it also turned two hard defects of
the team's prompt into OK on the one photo with a real defect (L6: two feet wrapped in duct
tape; RAILS_DAMAGE and RAILS_DEFORMATION went from DEFECT to OK, only the soft FEET_WEAR_DAMAGE
stayed). Version 3 therefore says that tape around a foot or a rail end is a missing cap and a
makeshift repair, and that the section takes away surface findings only.

What this can make worse, stated plainly: points 2 and 3 make OK easier to reach. Point 2 on
purpose (dry paint). Point 3 for the four items only; a rail bent in a direction the picture
does not show could now be answered OK where it was UNCLEAR. Whether that happens has NOT been
measured: tools/prompt_compare.py does the before/after count, it needs paid calls, and no
usable key was there on 29 Nov. Until it is measured on a ladder with a real defect, treat
SITE_SECTION as untested. Tape is the risky word: tape lying flat is not a defect, tape that
holds a part together is one (DGUV 208-016: no patch or bandage on a rail), and the section
says so in both directions.
"""
from __future__ import annotations

from . import visual_model

VERSION = "site-v3 on " + visual_model.INSPECTION_PROMPT_VERSION
# An item of ours, added to the list the checker answers. The team's code skips ids it does not
# know (tools/enrich_ladder.fill_record), so the answer is read here (out_of_use_tag).
TAG_ITEM = "OUT_OF_USE_TAG"
WHOLE_PART_ITEMS = ("RAILS_DEFORMATION", "RUNGS_DEFORMATION", "SPREADER_COMPLETE", "FEET_COMPLETE")   # CONFIRM with Paul and Mara

SITE_SECTION = f"""
This ladder stands on a construction site. It is used, dirty and stained with paint. Judge the
structure, not the surface.

A DEFECT is one of these, and nothing else:
- a rail, rung, step or platform that is bent, kinked, cracked, split or broken;
- a part that is missing: a rung or step, a foot cap, a hinge or locking part, the spreader
  strap or chain. A missing rung or step is visible in any overview: report it;
- a foot cap that is missing, hangs off or is worn through. Tape wrapped around a foot or around
  the lower end of a rail means the cap under it is missing or broken: FEET_COMPLETE is DEFECT
  and RAILS_NO_PATCH is DEFECT;
- a spreader strap or chain that is torn, detached at one end, or hangs slack while the ladder
  stands open;
- a makeshift repair: tape, wire, a clamp or a splint wrapped around or bound to a rail, a rail
  end, a rung, a joint or a foot, or a weld that is not the factory's.

NOT a defect. Do not report these as DEFECT, and do not answer UNCLEAR because of them:
- dried paint, paint splashes, plaster, mortar, cement or dust on any part;
- scratches, scuffs, a dull or discoloured surface without a dent or a crack;
- stickers, labels, inspection tags and colour marks that lie flat on one face of a part and do
  not go around it;
- a spreader strap that is only dirty.
If paint, dirt or tape covers a spot so completely that a crack or dent under it could not be
seen, answer UNCLEAR for that one item and name the spot in "requested_view". A few splashes
do not hide a crack.

NO_CONTAMINATION is DEFECT only for something a hand or a shoe would slip on: oil, grease, wet
paint or a layer of mud on a tread, rung or rail. Dry paint and dust are OK for this item.
RAILS_NO_PATCH is DEFECT only for a makeshift repair as described above. A sticker lying flat
is OK; tape that goes around a part is not.
This section takes surface findings away and nothing else. A rail or rung that looks bent,
dented, kinked or cracked is reported exactly as it would be without this section.

Do not answer UNCLEAR for a part you can plainly see. For {", ".join(WHOLE_PART_ITEMS)} the
whole part is what is judged, and a picture that shows the part completely is enough: answer
OK or DEFECT. Answer UNCLEAR for these four only if the part is hidden, cut off by the image
border, or too small or too blurred to see its outline. The rule above for sharp edges, wear,
fine cracks, joints and small fittings is unchanged: an overview cannot establish OK for those.

Answer one more item, with the same keys as the others:
{TAG_ITEM}: a tag, sign or block on the ladder that takes it out of use. On this site it is a box
clipped around a rail: black with the white words DO NOT USE and red sides; from the other side
it is a plain red block. Other wordings count too (GESPERRT, NICHT BENUTZEN, DEFEKT, OUT OF
SERVICE). DEFECT if such a tag or block is on the ladder: put the words you can read into
"remark", or "no words visible" for a plain red block. OK only if both rails are visible over
their whole length and carry none. UNCLEAR otherwise. A red object that is not on the ladder
(a sign on the wall, a fire extinguisher) is not a tag.
""".strip()

# The site section goes right before the list of item ids. (The team's prompt v5 no longer has the
# line "Return a JSON object with", which was the anchor before.)
_ANCHOR = "Item ids:"
if _ANCHOR not in visual_model.INSPECTION_PROMPT:      # the team changed their prompt: do not send a broken one
    raise RuntimeError("ssp/site_prompt.py: the team's prompt no longer has the line the site section is put before")
SITE_PROMPT = visual_model.INSPECTION_PROMPT.replace(_ANCHOR, SITE_SECTION + "\n\n" + _ANCHOR, 1)


def out_of_use_tag(result: dict) -> tuple[str | None, float | None, str]:
    """(finding, confidence, remark) of our TAG_ITEM in a checker answer; (None, None, "") if absent."""
    for entry in result.get("items") or []:
        if isinstance(entry, dict) and entry.get("id") == TAG_ITEM:
            conf = entry.get("confidence")
            return (entry.get("finding"), float(conf) if isinstance(conf, (int, float)) else None,
                    str(entry.get("remark") or ""))
    return None, None, ""


def analyze_ladder_site(crop):
    """ssp.visual_model.analyze_ladder with SITE_PROMPT. Same return value, one paid request.

    The team's function reads its prompt from a module variable when it is called; that
    variable is set for the length of this one call and put back. Not safe with two threads."""
    team_prompt = visual_model.INSPECTION_PROMPT
    visual_model.INSPECTION_PROMPT = SITE_PROMPT
    try:
        return visual_model.analyze_ladder(crop)
    finally:
        visual_model.INSPECTION_PROMPT = team_prompt
