package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;

import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.TagData;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Origin;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;

class TagRulesTest {

    private static LadderResult run(LadderInput in) {
        return new Inspector(CONFIG).inspect(in, "L-1", List.of());
    }

    private static LadderInput withTag(LadderInput p, TagData tag, List<quadcon.protocol.input.Observation> obs) {
        return new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(), p.detection(),
                p.placement(), tag, obs, p.issues());
    }

    @Test
    void thresholds() {
        assertEquals(Status.NOT_CHECKED, TagRules.evaluate(null).status());
        assertEquals(Status.NOT_CHECKED, TagRules.evaluate(new TagData(null, PHOTO)).status());
        assertEquals(Status.DEFECT, TagRules.evaluate(new TagData(TagRules.TAG_MIN_CONFIDENCE, PHOTO)).status());
        assertEquals(Status.DEFECT, TagRules.evaluate(new TagData(0.95, null)).status(), "a tag needs no photo to count");
        assertEquals(Status.NOT_CHECKED, TagRules.evaluate(new TagData(0.42, PHOTO)).status(), "maybe a tag");
        assertEquals(Status.OK, TagRules.evaluate(new TagData(0.1, PHOTO)).status());
        assertEquals(Status.NOT_CHECKED, TagRules.evaluate(new TagData(0.0, null)).status(), "OK needs a photo");
    }

    @Test
    void a1IsAHardItemOutsideTheForm() {
        CheckItem a1 = CheckItem.OUT_OF_SERVICE_TAG;
        assertEquals(quadcon.protocol.model.Phase.HARD, a1.phase());
        assertEquals(Origin.TAG, a1.origin());
        assertFalse(a1.section().onForm());
    }

    @Test
    void taggedLadderIsNotOkWithoutDamageCheck() {
        LadderInput in = withTag(TestData.perfectStepladder(), new TagData(0.83, PHOTO), List.of());
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertTrue(r.outOfService());
        assertEquals(List.of(CheckItem.OUT_OF_SERVICE_TAG), r.reasons().stream().map(ItemResult::item).toList());
        assertTrue(r.openItems().isEmpty(), "skipped items are not a to-do list: " + r.openItems());
        ItemResult rails = r.items().stream().filter(i -> i.item() == CheckItem.RAILS_DAMAGE).findFirst().orElseThrow();
        assertEquals(Status.NOT_CHECKED, rails.status());
        assertEquals(TagRules.SKIPPED, rails.remark());
        assertTrue(r.evidencePhotos().contains(PHOTO));
    }

    @Test
    void defectsSeenOnATaggedLadderAreStillReported() {
        LadderInput in = withTag(TestData.perfectStepladder(), new TagData(0.83, PHOTO),
                List.of(TestData.obs(CheckItem.RAILS_DAMAGE, Finding.DEFECT, 0.95)));
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertTrue(r.reasons().stream().anyMatch(i -> i.item() == CheckItem.RAILS_DAMAGE));
    }

    @Test
    void uncertainTagIsNeverOk() {
        LadderResult r = run(withTag(TestData.perfectStepladder(), new TagData(0.42, PHOTO),
                TestData.perfectStepladder().observations()));
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertFalse(r.outOfService());
    }

    @Test
    void notLookedForIsNeverOk() {
        LadderResult r = run(withTag(TestData.perfectStepladder(), null, TestData.perfectStepladder().observations()));
        assertNotEquals(Verdict.OK, r.verdict());
    }

    @Test
    void noTagLeavesTheNormalInspection() {
        LadderResult r = run(TestData.perfectStepladder());
        assertEquals(Verdict.OK, r.verdict(), r.openItems() + " " + r.issues());
        assertFalse(r.outOfService());
    }
}
