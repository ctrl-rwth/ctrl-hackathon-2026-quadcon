package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;

import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.Observation;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Verdict;

/** Function and lubrication cannot be judged by camera: left to a person, they do not stop an OK. */
class PersonOnlyTest {

    private static LadderResult run(List<Observation> obs) {
        LadderInput p = TestData.perfectStepladder();
        LadderInput in = new LadderInput(p.sourceFile(), p.inspectedAt(), p.overviewPhoto(), p.label(), p.detection(),
                p.placement(), p.tag(), obs, p.issues());
        return new Inspector(CONFIG).inspect(in, "L-1", List.of());
    }

    private static List<Observation> withoutPersonItems() {
        return TestData.perfectStepladder().observations().stream().filter(o -> !o.item().personOnly()).toList();
    }

    @Test
    void stepladderWithoutFunctionChecksCanBeOk() {
        LadderResult r = run(withoutPersonItems());
        assertEquals(Verdict.OK, r.verdict(), r.openItems() + " " + r.issues());
        assertEquals(List.of(CheckItem.SPREADER_FUNCTION, CheckItem.FITTINGS_FUNCTION, CheckItem.FITTINGS_LUBRICATION),
                r.personItems().stream().map(ItemResult::item).toList());
        assertTrue(r.openItems().isEmpty());
    }

    @Test
    void aReportedFunctionDefectStillCounts() {
        List<Observation> obs = new java.util.ArrayList<>(withoutPersonItems());
        obs.add(TestData.obs(CheckItem.SPREADER_FUNCTION, Finding.DEFECT, 0.95));
        assertEquals(Verdict.NOT_OK, run(obs).verdict());
    }

    @Test
    void otherMissingItemsStillBlockOk() {
        List<Observation> obs = withoutPersonItems().stream().filter(o -> o.item() != CheckItem.RAILS_DAMAGE).toList();
        assertEquals(Verdict.PLEASE_CHECK, run(obs).verdict());
    }
}
