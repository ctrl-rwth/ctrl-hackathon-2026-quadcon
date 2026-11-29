package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;
import static quadcon.protocol.rules.TestData.allOk;
import static quadcon.protocol.rules.TestData.detection;
import static quadcon.protocol.rules.TestData.goodLabel;
import static quadcon.protocol.rules.TestData.ground;
import static quadcon.protocol.rules.TestData.input;
import static quadcon.protocol.rules.TestData.label;
import static quadcon.protocol.rules.TestData.leaning;
import static quadcon.protocol.rules.TestData.obs;
import static quadcon.protocol.rules.TestData.replace;
import static quadcon.protocol.rules.TestData.without;

import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.input.DetectionData;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.PlacementData;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.TreadType;
import quadcon.protocol.model.Verdict;

/** One test per ladder state of the challenge course, plus the failure modes of the input. */
class InspectorScenarioTest {

    private final Inspector inspector = new Inspector(CONFIG);

    private LadderResult run(LadderInput in) {
        return inspector.inspect(in, "TEST", List.of());
    }

    private static Status status(LadderResult r, CheckItem item) {
        return r.items().stream().filter(i -> i.item() == item).findFirst().orElseThrow().status();
    }

    // --- states on the course -------------------------------------------------------------

    @Test
    void checkedThisMonthIsOk() {
        LadderInput in = input(label(LadderType.STEPLADDER, 2026, 11, false), detection(LadderType.STEPLADDER),
                ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.OK, r.verdict(), r.openItems() + " " + r.issues());
        assertEquals(Status.NOT_APPLICABLE, status(r, CheckItem.PLACEMENT_ANGLE));
        assertEquals(Status.NOT_APPLICABLE, status(r, CheckItem.RAILS_WOOD_PROTECTION));
    }

    @Test
    void perfectLeaningLadderIsOk() {
        LadderResult r = run(TestData.perfectLeaningLadder());
        assertEquals(Verdict.OK, r.verdict(), r.openItems() + " " + r.issues());
        assertEquals(Status.NOT_APPLICABLE, status(r, CheckItem.SPREADER_FUNCTION));
        assertEquals(Status.NOT_APPLICABLE, status(r, CheckItem.FITTINGS_LUBRICATION));
    }

    @Test
    void overdueIsNotOk() {
        LadderInput in = input(label(LadderType.STEPLADDER, 2026, 3, false), detection(LadderType.STEPLADDER),
                ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertEquals(CheckItem.LABEL_VALID, r.reasons().get(0).item());
    }

    @Test
    void emptyGridIsNotOk() {
        LadderInput in = input(label(LadderType.STEPLADDER, null, null, true), detection(LadderType.STEPLADDER),
                ground(), allOk(LadderType.STEPLADDER));
        assertEquals(Verdict.NOT_OK, run(in).verdict());
    }

    @Test
    void dirtyLabelIsPleaseCheck() {
        LabelData dirty = new LabelData(true, false, 0.9, PHOTO, null, null, null, null, null, null,
                null, null, null, null, null, null);
        LadderInput in = input(dirty, detection(LadderType.STEPLADDER), ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertEquals(Status.DEFECT, status(r, CheckItem.LABEL_PRESENT));
        assertEquals(Status.NOT_CHECKED, status(r, CheckItem.LABEL_VALID));
    }

    @Test
    void looseSpreaderIsNotOk() {
        var items = replace(allOk(LadderType.STEPLADDER), obs(CheckItem.SPREADER_FUNCTION, Finding.DEFECT, 0.9));
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), detection(LadderType.STEPLADDER), ground(), items);
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertEquals(CheckItem.SPREADER_FUNCTION, r.reasons().get(0).item());
    }

    @Test
    void tooSteepIsNotOk() {
        LadderInput in = input(goodLabel(LadderType.LEANING_LADDER), detection(LadderType.LEANING_LADDER),
                leaning(78.0, 1.0), allOk(LadderType.LEANING_LADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertTrue(r.reasons().get(0).remark().startsWith("zu steil"));
    }

    @Test
    void tooFlatIsNotOk() {
        LadderInput in = input(goodLabel(LadderType.LEANING_LADDER), detection(LadderType.LEANING_LADDER),
                leaning(52.0, 1.0), allOk(LadderType.LEANING_LADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertTrue(r.reasons().get(0).remark().startsWith("zu flach"));
    }

    @Test
    void angleBorderlineIsPleaseCheck() {
        LadderInput in = input(goodLabel(LadderType.LEANING_LADDER), detection(LadderType.LEANING_LADDER),
                leaning(69.5, 1.0), allOk(LadderType.LEANING_LADDER));
        assertEquals(Verdict.PLEASE_CHECK, run(in).verdict());
    }

    @Test
    void onPalletIsNotOk() {
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), detection(LadderType.STEPLADDER),
                new PlacementData(null, null, true, 0.9, PHOTO), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.NOT_OK, r.verdict());
        assertEquals(CheckItem.PLACEMENT_GROUND, r.reasons().get(0).item());
    }

    // --- input failure modes: must never be OK -------------------------------------------

    @Test
    void emptyInputIsPleaseCheck() {
        LadderInput in = new LadderInput(Path.of("x.json"), null, null, null, null, null, List.of(), List.of());
        LadderResult r = run(in);
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertTrue(r.items().stream().noneMatch(i -> i.status() == Status.OK));
    }

    @Test
    void readerIssueForcesPleaseCheck() {
        LadderInput p = TestData.perfectStepladder();
        LadderInput in = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(),
                p.detection(), p.placement(), p.tag(), p.observations(), List.of("Feld x: Zahl erwartet"));
        assertEquals(Verdict.PLEASE_CHECK, run(in).verdict());
    }

    @Test
    void missingSingleItemIsPleaseCheck() {
        // A camera item (lubrication is left to a person since 29 Nov, see PersonOnlyTest)
        var items = without(allOk(LadderType.STEPLADDER), CheckItem.RUNGS_RAIL_JOINT);
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), detection(LadderType.STEPLADDER), ground(), items);
        LadderResult r = run(in);
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertEquals(CheckItem.RUNGS_RAIL_JOINT, r.openItems().get(0).item());
    }

    @Test
    void lowConfidenceDefectIsPleaseCheckNotOk() {
        var items = replace(allOk(LadderType.STEPLADDER), obs(CheckItem.RAILS_DAMAGE, Finding.DEFECT, 0.5));
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), detection(LadderType.STEPLADDER), ground(), items);
        assertEquals(Verdict.PLEASE_CHECK, run(in).verdict());
    }

    @Test
    void conflictingTypeIsPleaseCheck() {
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), detection(LadderType.LEANING_LADDER),
                ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertTrue(r.issues().stream().anyMatch(s -> s.contains("Leitertyp widersprüchlich")));
        assertEquals(Status.NOT_CHECKED, status(r, CheckItem.SPREADER_FUNCTION));
    }

    @Test
    void unknownTypeMakesTypeDependentItemsUnclear() {
        DetectionData noType = new DetectionData(null, null, Material.ALUMINIUM, 0.9, TreadType.STEPS, 0.9, false, false);
        LabelData labelNoType = new LabelData(true, true, 0.95, PHOTO, "LE1", "LE1", null, null,
                Material.ALUMINIUM, TreadType.STEPS, null, null, null, false, 2027, 4);
        LadderInput in = input(labelNoType, noType, ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertEquals(Status.NOT_CHECKED, status(r, CheckItem.SPREADER_FUNCTION));
        assertEquals(Status.NOT_CHECKED, status(r, CheckItem.PLACEMENT_ANGLE));
    }

    @Test
    void lowConfidenceTypeIsIgnored() {
        DetectionData weak = new DetectionData(LadderType.LEANING_LADDER, 0.3, null, null, null, null, false, false);
        LadderInput in = input(goodLabel(LadderType.STEPLADDER), weak, ground(), allOk(LadderType.STEPLADDER));
        LadderResult r = run(in);
        assertEquals(LadderType.STEPLADDER, r.profile().type());
        assertEquals(Verdict.OK, r.verdict(), r.openItems() + " " + r.issues());
    }

    @Test
    void lowConfidenceLabelIsPleaseCheck() {
        LabelData weak = new LabelData(true, true, 0.4, PHOTO, "LE1", "LE1", null, LadderType.STEPLADDER,
                Material.ALUMINIUM, TreadType.STEPS, null, null, null, false, 2027, 4);
        LadderInput in = input(weak, detection(LadderType.STEPLADDER), ground(), allOk(LadderType.STEPLADDER));
        assertEquals(Verdict.PLEASE_CHECK, run(in).verdict());
    }

    @Test
    void everyItemIsEvaluatedExactlyOnce() {
        LadderResult r = run(TestData.perfectStepladder());
        assertEquals(CheckItem.values().length, r.items().size());
    }

    @Test
    void inspectedAtLaterThanTodayIsUsedAsReference() {
        LadderInput p = TestData.perfectStepladder();
        LadderInput future = new LadderInput(p.sourceFile(),
                p.inspectedAt().plusYears(1), p.overviewPhoto(), p.label(), p.detection(), p.placement(),
                p.tag(), p.observations(), List.of());
        // label valid until 04/2027, inspection in 11/2027 -> overdue
        assertEquals(Verdict.NOT_OK, run(future).verdict());
    }
}
