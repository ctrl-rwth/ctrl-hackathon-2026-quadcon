package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;
import static quadcon.protocol.rules.TestData.TODAY;

import org.junit.jupiter.api.Test;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.TreadType;

class LabelRulesTest {

    private static LabelData label(Boolean present, Boolean readable, Double conf, Integer year, Integer month,
                                   Boolean gridEmpty) {
        return new LabelData(present, readable, conf, PHOTO, "LE1", "LE1", null, LadderType.STEPLADDER,
                Material.ALUMINIUM, TreadType.STEPS, null, null, null, gridEmpty, year, month);
    }

    private static Status valid(Integer year, Integer month, Boolean gridEmpty) {
        LabelData l = label(true, true, 0.95, year, month, gridEmpty);
        return LabelRules.valid(l, LabelRules.present(l, CONFIG), TODAY, CONFIG).status();
    }

    @Test
    void presentRules() {
        assertEquals(Status.NOT_CHECKED, LabelRules.present(null, CONFIG).status());
        assertEquals(Status.OK, LabelRules.present(label(true, true, 0.9, 2027, 1, false), CONFIG).status());
        assertEquals(Status.DEFECT, LabelRules.present(label(false, null, 0.9, null, null, null), CONFIG).status());
        assertEquals(Status.DEFECT, LabelRules.present(label(true, false, 0.9, null, null, null), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, LabelRules.present(label(true, null, 0.9, null, null, null), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, LabelRules.present(label(true, true, 0.5, 2027, 1, false), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, LabelRules.present(label(true, true, null, 2027, 1, false), CONFIG).status());
    }

    @Test
    void presentWithoutPhotoIsNotOk() {
        LabelData l = new LabelData(true, true, 0.9, null, null, null, null, null, null, null,
                null, null, null, false, 2027, 1);
        assertEquals(Status.NOT_CHECKED, LabelRules.present(l, CONFIG).status());
    }

    @Test
    void currentMonthIsStillValid() {
        assertEquals(Status.OK, valid(2026, 11, false));
    }

    @Test
    void lastMonthIsOverdue() {
        assertEquals(Status.DEFECT, valid(2026, 10, false));
    }

    @Test
    void twoDigitYearIsAccepted() {
        assertEquals(Status.OK, valid(27, 3, false));
        assertEquals(Status.DEFECT, valid(26, 3, false)); // ladder_01: "26", March/April -> overdue in Nov 2026
    }

    @Test
    void emptyGridIsDefect() {
        assertEquals(Status.DEFECT, valid(null, null, true));
    }

    @Test
    void emptyGridWithDateIsContradiction() {
        assertEquals(Status.NOT_CHECKED, valid(2027, 1, true));
    }

    @Test
    void missingMonth() {
        assertEquals(Status.DEFECT, valid(2025, null, false));      // whole year past
        assertEquals(Status.NOT_CHECKED, valid(2026, null, false)); // could be Nov or Dec, or overdue
        assertEquals(Status.NOT_CHECKED, valid(2027, null, false)); // month unreadable, no proof
    }

    @Test
    void implausibleValues() {
        assertEquals(Status.NOT_CHECKED, valid(null, 5, false));
        assertEquals(Status.NOT_CHECKED, valid(2030, 1, false)); // > 3 years ahead
        assertEquals(Status.NOT_CHECKED, valid(1999, 1, false));
        assertEquals(Status.NOT_CHECKED, valid(2027, 13, false));
        assertEquals(Status.NOT_CHECKED, valid(2027, 0, false));
    }

    @Test
    void validityNotCheckedIfLabelNotReadable() {
        LabelData l = label(true, false, 0.95, 2027, 1, false);
        assertEquals(Status.NOT_CHECKED, LabelRules.valid(l, LabelRules.present(l, CONFIG), TODAY, CONFIG).status());
    }

    @Test
    void laterReferenceDateFindsOverdue() {
        LabelData l = label(true, true, 0.95, 2026, 12, false);
        var present = LabelRules.present(l, CONFIG);
        assertEquals(Status.OK, LabelRules.valid(l, present, TODAY, CONFIG).status());
        assertEquals(Status.DEFECT, LabelRules.valid(l, present, TODAY.plusMonths(2), CONFIG).status());
    }

    @Test
    void nextInspectionText() {
        assertEquals("04/2027", LabelRules.nextInspectionText(label(true, true, 0.9, 27, 4, false), CONFIG));
        assertEquals("2027", LabelRules.nextInspectionText(label(true, true, 0.9, 2027, null, false), CONFIG));
        assertNull(LabelRules.nextInspectionText(label(true, true, 0.9, null, null, true), CONFIG));
        assertNull(LabelRules.nextInspectionText(label(true, true, 0.9, 2027, 13, false), CONFIG));
        assertNull(LabelRules.nextInspectionText(null, CONFIG));
    }

    private static ItemResult withCandidates(Integer year, Integer month, java.util.List<Integer> candidates) {
        LabelData l = new LabelData(true, true, 0.95, PHOTO, "LE1", "LE1", null, LadderType.STEPLADDER,
                Material.ALUMINIUM, TreadType.STEPS, null, null, null, false, year, month, candidates);
        return LabelRules.valid(l, LabelRules.present(l, CONFIG), TODAY, CONFIG);
    }

    @Test
    void ambiguousMarkingAllOverdueIsDefect() {
        // ladder_01: year 26, stroke over 03 and 04 -> overdue either way (today 11/2026)
        ItemResult r = withCandidates(26, null, java.util.List.of(3, 4));
        assertEquals(Status.DEFECT, r.status());
        assertTrue(r.remark().contains("03/04/2026"), r.remark());
    }

    @Test
    void ambiguousMarkingAroundTodayIsNeverOk() {
        assertEquals(Status.NOT_CHECKED, withCandidates(2026, null, java.util.List.of(10, 11)).status());
        assertEquals(Status.NOT_CHECKED, withCandidates(2026, 11, java.util.List.of(10, 11)).status());
        assertEquals(Status.NOT_CHECKED, withCandidates(2026, 12, java.util.List.of(12, 1)).status());
    }

    @Test
    void singleCandidateWithoutCommittedMonatOnlyDecidesOverdue() {
        assertEquals(Status.DEFECT, withCandidates(2026, null, java.util.List.of(5)).status());
        assertEquals(Status.NOT_CHECKED, withCandidates(2027, null, java.util.List.of(5)).status());
    }

    @Test
    void monthContradictingMarkingIsUnclear() {
        assertEquals(Status.NOT_CHECKED, withCandidates(2027, 4, java.util.List.of(5)).status());
        assertEquals(Status.OK, withCandidates(2027, 4, java.util.List.of(4)).status());
        assertEquals(Status.OK, withCandidates(2027, 4, java.util.List.of()).status());
    }

    @Test
    void invalidCandidateIsUnclear() {
        assertEquals(Status.NOT_CHECKED, withCandidates(2027, 4, java.util.List.of(4, 13)).status());
    }

    @Test
    void ambiguousMarkingShowsOnlyYear() {
        LabelData l = new LabelData(true, true, 0.95, PHOTO, null, null, null, null, null, null, null, null,
                null, false, 2027, 4, java.util.List.of(3, 4));
        assertEquals("2027", LabelRules.nextInspectionText(l, CONFIG));
    }

    @Test
    void remarksExplainTheResult() {
        LabelData l = label(true, true, 0.95, 2026, 3, false);
        String remark = LabelRules.valid(l, LabelRules.present(l, CONFIG), TODAY, CONFIG).remark();
        assertTrue(remark.contains("überfällig seit 03/2026"), remark);
    }
}
