package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.Observation;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Verdict;

/** Stufe PRAXIS (default): only defects, suspected defects, the label and input problems stop an OK. */
class PraxisTest {

    private static final Config PRAXIS = Config.defaults(TestData.TODAY);

    private static LadderResult run(LadderInput p, List<Observation> obs, List<String> issues) {
        LadderInput in = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(), p.detection(),
                p.placement(), p.tag(), obs, issues);
        return new Inspector(PRAXIS).inspect(in, "L-1", List.of());
    }

    @Test
    void defaultIsPraxis() {
        assertEquals(Config.Stufe.PRAXIS, PRAXIS.stufe());
    }

    @Test
    void notSeenIsAHintNotAReasonAgainstOk() {
        List<Observation> obs = TestData.perfectStepladder().observations().stream()
                .map(o -> o.item() == CheckItem.RAILS_DEFORMATION ? o
                        : new Observation(o.item(), Finding.UNCLEAR, 0.5, "Nahaufnahme nötig", o.photo())).toList();
        LadderResult r = run(TestData.perfectStepladder(), obs, List.of());
        assertEquals(Verdict.OK, r.verdict(), r.openItems().toString());
        assertTrue(r.hints().size() > 10, r.hints().toString());
        assertTrue(quadcon.protocol.output.TextsAccess.verdict(r).contains("nicht einsehbar"));
    }

    @Test
    void labelOnlyWithoutAnyVisualCheckIsNotOk() {
        LadderResult r = run(TestData.perfectStepladder(), List.of(), List.of());
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertTrue(r.openItems().stream().anyMatch(i -> i.item() == CheckItem.RAILS_DAMAGE), r.openItems().toString());
    }

    @Test
    void lookedAtButUnclearIsAHint() {
        List<Observation> obs = TestData.perfectStepladder().observations().stream()
                .map(o -> new Observation(o.item(), Finding.UNCLEAR, 0.5, "zu weit weg", o.photo())).toList();
        LadderResult r = run(TestData.perfectStepladder(), obs, List.of());
        assertEquals(Verdict.OK, r.verdict(), r.openItems().toString());
    }

    @Test
    void suspectedDefectStillStopsOk() {
        List<Observation> obs = TestData.perfectStepladder().observations().stream()
                .map(o -> o.item() == CheckItem.RAILS_DAMAGE ? TestData.obs(CheckItem.RAILS_DAMAGE, Finding.DEFECT, 0.5) : o)
                .toList();
        LadderResult r = run(TestData.perfectStepladder(), obs, List.of());
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertEquals(CheckItem.RAILS_DAMAGE, r.openItems().get(0).item());
    }

    @Test
    void suspectedSoftDefectIsOnlyAHint() {
        List<Observation> obs = TestData.perfectStepladder().observations().stream()
                .map(o -> o.item() == CheckItem.RUNGS_WEAR ? TestData.obs(CheckItem.RUNGS_WEAR, Finding.DEFECT, 0.4) : o)
                .toList();
        LadderResult r = run(TestData.perfectStepladder(), obs, List.of());
        assertEquals(Verdict.OK, r.verdict(), r.openItems().toString());
        assertTrue(r.hints().stream().anyMatch(i -> i.item() == CheckItem.RUNGS_WEAR));
    }

    @Test
    void knownLeaningLadderWithoutAngleStopsOk() {
        LadderInput p = TestData.perfectLeaningLadder();
        LadderInput noAngle = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(),
                p.detection(), null, p.tag(), p.observations(), List.of());
        LadderResult r = new Inspector(PRAXIS).inspect(noAngle, "L-1", List.of());
        assertEquals(Verdict.PLEASE_CHECK, r.verdict());
        assertTrue(r.openItems().stream().anyMatch(i -> i.item() == CheckItem.PLACEMENT_ANGLE));
    }

    @Test
    void suspicionIsNotHiddenByAnUnknownType() {
        var unknown = new quadcon.protocol.model.LadderProfile(null, null, null, null, null);
        ItemResult r = ItemEvaluator.evaluate(CheckItem.FITTINGS_DAMAGE_CORROSION,
                List.of(TestData.obs(CheckItem.FITTINGS_DAMAGE_CORROSION, Finding.DEFECT, 0.65)),
                ApplicabilityRules.of(CheckItem.FITTINGS_DAMAGE_CORROSION, unknown), PRAXIS);
        assertTrue(r.suspected(), r.toString());
    }

    @Test
    void confidentHardDefectIsNotOk() {
        List<Observation> obs = List.of(TestData.obs(CheckItem.SPREADER_COMPLETE, Finding.DEFECT, 0.9));
        assertEquals(Verdict.NOT_OK, run(TestData.perfectStepladder(), obs, List.of()).verdict());
    }

    @Test
    void missingLabelStillStopsOk() {
        LadderInput p = TestData.perfectStepladder();
        LadderInput noLabel = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), null, p.detection(),
                p.placement(), p.tag(), p.observations(), List.of());
        assertEquals(Verdict.PLEASE_CHECK, new Inspector(PRAXIS).inspect(noLabel, "L-1", List.of()).verdict());
    }

    @Test
    void inputProblemsStillStopOk() {
        assertEquals(Verdict.PLEASE_CHECK,
                run(TestData.perfectStepladder(), TestData.perfectStepladder().observations(),
                        List.of("Feld x: Zahl erwartet")).verdict());
    }

    @Test
    void possibleTagStopsOk() {
        LadderInput p = TestData.perfectStepladder();
        LadderInput in = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(), p.detection(),
                p.placement(), new quadcon.protocol.input.TagData(0.4, TestData.PHOTO), p.observations(), List.of());
        assertEquals(Verdict.PLEASE_CHECK, new Inspector(PRAXIS).inspect(in, "L-1", List.of()).verdict());
    }
}
