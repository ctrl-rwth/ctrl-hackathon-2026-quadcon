"""ssp/site_prompt.py: the team's prompt is kept whole, our section is added, and it is put back."""
from ssp import site_prompt, visual_model


def test_the_teams_prompt_is_kept_and_the_section_is_added_once():
    team = visual_model.INSPECTION_PROMPT
    assert site_prompt.SITE_PROMPT.replace(site_prompt.SITE_SECTION + "\n\n", "", 1) == team
    # the team's fine-detail rule stays (wording of prompt v5)
    assert "An overview alone\n  never shows sharp edges, wear, fine cracks, joints or small fittings" in site_prompt.SITE_PROMPT
    for word in ("dried paint", "dust", "scratches", "Tape wrapped around a foot", "bent", "cracked", "foot cap", "spreader strap"):
        assert word in site_prompt.SITE_SECTION


def test_the_site_prompt_is_sent_and_the_teams_prompt_is_put_back(monkeypatch):
    sent = []
    monkeypatch.setattr(visual_model, "analyze_ladder", lambda crop: (sent.append(visual_model.INSPECTION_PROMPT) or ({"items": []}, None)))
    before = visual_model.INSPECTION_PROMPT
    site_prompt.analyze_ladder_site(object())
    assert sent == [site_prompt.SITE_PROMPT] and visual_model.INSPECTION_PROMPT == before


def test_the_out_of_use_item_is_asked_and_read_back():
    assert site_prompt.TAG_ITEM in site_prompt.SITE_SECTION and "DO NOT USE" in site_prompt.SITE_SECTION
    answer = {"items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9},
                        {"id": site_prompt.TAG_ITEM, "finding": "DEFECT", "confidence": 0.95, "remark": "DO NOT USE"}]}
    assert site_prompt.out_of_use_tag(answer) == ("DEFECT", 0.95, "DO NOT USE")
    assert site_prompt.out_of_use_tag({"items": []}) == (None, None, "")
