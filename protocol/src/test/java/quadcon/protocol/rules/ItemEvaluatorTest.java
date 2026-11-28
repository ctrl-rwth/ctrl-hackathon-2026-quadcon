package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;

import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.Observation;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

class ItemEvaluatorTest {

    private static final CheckItem ITEM = CheckItem.SPREADER_FUNCTION;

    private static Status eval(Applicability a, Observation... obs) {
        return ItemEvaluator.evaluate(ITEM, List.of(obs), a, CONFIG).status();
    }

    private static Observation o(Finding f, Double conf) {
        return new Observation(ITEM, f, conf, null, PHOTO);
    }

    @Test
    void okNeedsConfidenceAtThreshold() {
        assertEquals(Status.OK, eval(Applicability.APPLICABLE, o(Finding.OK, 0.80)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.OK, 0.7999)));
    }

    @Test
    void okNeedsPhoto() {
        var noPhoto = new Observation(ITEM, Finding.OK, 0.99, null, null);
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, noPhoto));
    }

    @Test
    void defectNeedsConfidenceButNoPhoto() {
        var noPhoto = new Observation(ITEM, Finding.DEFECT, 0.9, "Gurt lose", null);
        assertEquals(Status.DEFECT, eval(Applicability.APPLICABLE, noPhoto));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.DEFECT, 0.5)));
    }

    @Test
    void unclearMissingOrInvalidIsNeverOk() {
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.UNCLEAR, 0.99)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(null, 0.99)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.OK, null)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE));
    }

    @Test
    void worstObservationWins() {
        assertEquals(Status.DEFECT, eval(Applicability.APPLICABLE, o(Finding.OK, 0.99), o(Finding.DEFECT, 0.9)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.OK, 0.99), o(Finding.UNCLEAR, 0.9)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.APPLICABLE, o(Finding.OK, 0.99), o(Finding.OK, 0.3)));
        assertEquals(Status.OK, eval(Applicability.APPLICABLE, o(Finding.OK, 0.99), o(Finding.OK, 0.85)));
    }

    @Test
    void allOkReportsLowestConfidence() {
        var r = ItemEvaluator.evaluate(ITEM, List.of(o(Finding.OK, 0.99), o(Finding.OK, 0.85)),
                Applicability.APPLICABLE, CONFIG);
        assertEquals(0.85, r.confidence());
    }

    @Test
    void typeFilter() {
        assertEquals(Status.NOT_APPLICABLE, eval(Applicability.NOT_APPLICABLE));
        assertEquals(Status.NOT_APPLICABLE, eval(Applicability.NOT_APPLICABLE, o(Finding.OK, 0.99)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.UNKNOWN, o(Finding.OK, 0.99)));
        assertEquals(Status.NOT_CHECKED, eval(Applicability.UNKNOWN));
    }

    @Test
    void confidentDefectWinsOverTypeFilter() {
        // Type says "no spreader", camera sees a broken one: the type is probably wrong.
        assertEquals(Status.DEFECT, eval(Applicability.NOT_APPLICABLE, o(Finding.DEFECT, 0.9)));
        assertEquals(Status.DEFECT, eval(Applicability.UNKNOWN, o(Finding.DEFECT, 0.9)));
    }
}
