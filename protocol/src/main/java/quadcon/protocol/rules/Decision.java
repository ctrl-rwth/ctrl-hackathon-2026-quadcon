package quadcon.protocol.rules;

import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Set;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Phase;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;

/**
 * Output rule from leiterpruefung_entscheidungslogik.md, section 2:
 * <pre>
 *   hard defect                 -> NOT_OK (reasons, plus the check list)
 *   else check list not empty   -> PLEASE_CHECK
 *   else                        -> OK
 * </pre>
 * Check list = unclear items (both phases) + soft defects + general issues (input, identity).
 */
public final class Decision {

    private Decision() {
    }

    /**
     * @param reasons   hard defects (why NOT_OK)
     * @param openItems check list items ("Sammelliste")
     * @param issues    general issues, also part of the check list
     */
    public record Outcome(Verdict verdict, List<ItemResult> reasons, List<ItemResult> openItems, List<String> issues) {
    }

    public static Outcome decide(List<ItemResult> items, List<String> generalIssues) {
        List<ItemResult> reasons = new ArrayList<>();
        List<ItemResult> open = new ArrayList<>();
        List<String> issues = new ArrayList<>(generalIssues);

        Set<CheckItem> seen = EnumSet.noneOf(CheckItem.class);
        for (ItemResult r : items) {
            if (!seen.add(r.item())) {
                issues.add("interner Fehler: Prüfpunkt " + r.item().number() + " doppelt bewertet");
            }
            if (r.status() == Status.DEFECT && r.item().phase() == Phase.HARD) {
                reasons.add(r);
            } else if (r.status() == Status.DEFECT || r.status() == Status.NOT_CHECKED) {
                open.add(r);
            }
        }
        // Safety net: an item that was never evaluated must not silently count as OK.
        for (CheckItem item : CheckItem.values()) {
            if (!seen.contains(item)) {
                issues.add("interner Fehler: Prüfpunkt " + item.number() + " nicht bewertet");
            }
        }

        Verdict verdict;
        if (!reasons.isEmpty()) {
            verdict = Verdict.NOT_OK;
        } else if (!open.isEmpty() || !issues.isEmpty()) {
            verdict = Verdict.PLEASE_CHECK;
        } else {
            verdict = Verdict.OK;
        }
        return new Outcome(verdict, reasons, open, issues);
    }
}
