package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;

class DecisionTest {

    private static List<ItemResult> all(Status status) {
        List<ItemResult> list = new ArrayList<>();
        for (CheckItem item : CheckItem.values()) {
            list.add(new ItemResult(item, status, 0.9, null, null));
        }
        return list;
    }

    private static List<ItemResult> with(List<ItemResult> list, CheckItem item, Status status) {
        List<ItemResult> out = new ArrayList<>();
        for (ItemResult r : list) {
            out.add(r.item() == item ? new ItemResult(item, status, 0.9, null, null) : r);
        }
        return out;
    }

    @Test
    void allOkIsOk() {
        assertEquals(Verdict.OK, Decision.decide(all(Status.OK), List.of()).verdict());
    }

    @Test
    void notApplicableDoesNotCount() {
        var items = with(all(Status.OK), CheckItem.SPREADER_FUNCTION, Status.NOT_APPLICABLE);
        assertEquals(Verdict.OK, Decision.decide(items, List.of()).verdict());
    }

    @Test
    void hardDefectIsNotOk() {
        var out = Decision.decide(with(all(Status.OK), CheckItem.SPREADER_FUNCTION, Status.DEFECT), List.of());
        assertEquals(Verdict.NOT_OK, out.verdict());
        assertEquals(CheckItem.SPREADER_FUNCTION, out.reasons().get(0).item());
    }

    @Test
    void softDefectGoesToCheckList() {
        var out = Decision.decide(with(all(Status.OK), CheckItem.FITTINGS_LUBRICATION, Status.DEFECT), List.of());
        assertEquals(Verdict.PLEASE_CHECK, out.verdict());
        assertEquals(1, out.openItems().size());
    }

    @Test
    void unclearInEitherPhaseGoesToCheckList() {
        assertEquals(Verdict.PLEASE_CHECK, Decision.decide(
                with(all(Status.OK), CheckItem.RAILS_DAMAGE, Status.NOT_CHECKED), List.of()).verdict());
        assertEquals(Verdict.PLEASE_CHECK, Decision.decide(
                with(all(Status.OK), CheckItem.RAILS_WEAR, Status.NOT_CHECKED), List.of()).verdict());
    }

    @Test
    void hardDefectWinsAndKeepsCheckList() {
        var items = with(with(all(Status.OK), CheckItem.RAILS_DAMAGE, Status.DEFECT),
                CheckItem.RAILS_WEAR, Status.NOT_CHECKED);
        var out = Decision.decide(items, List.of("x"));
        assertEquals(Verdict.NOT_OK, out.verdict());
        assertEquals(1, out.openItems().size());
        assertEquals(1, out.issues().size());
    }

    @Test
    void generalIssueForcesPleaseCheck() {
        assertEquals(Verdict.PLEASE_CHECK, Decision.decide(all(Status.OK), List.of("ID fehlt")).verdict());
    }

    @Test
    void missingItemIsNeverSilentlyOk() {
        var items = new ArrayList<>(all(Status.OK));
        items.remove(0);
        var out = Decision.decide(items, List.of());
        assertEquals(Verdict.PLEASE_CHECK, out.verdict());
        assertTrue(out.issues().get(0).contains("nicht bewertet"));
    }

    @Test
    void duplicateItemIsReported() {
        var items = new ArrayList<>(all(Status.OK));
        items.add(items.get(0));
        assertEquals(Verdict.PLEASE_CHECK, Decision.decide(items, List.of()).verdict());
    }

    @Test
    void emptyInputIsPleaseCheck() {
        var out = Decision.decide(List.of(), List.of());
        assertEquals(Verdict.PLEASE_CHECK, out.verdict());
    }
}
