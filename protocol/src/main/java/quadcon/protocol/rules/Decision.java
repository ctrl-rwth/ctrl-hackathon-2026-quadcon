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
 *
 * <p>Stufe PRAXIS: only suspected items, label items, hard items nobody looked at, an unmeasured
 * leaning angle and general issues stop an OK; see blocks().
 *
 * <p>Function and lubrication items (CheckItem.personOnly) without a finding are left to a
 * competent person: listed in the protocol, but they neither block OK nor go on the check list.
 *
 * <p>Ladder tagged "do not use" (item A1): NOT_OK through A1, which is a hard defect. Items that
 * were not checked do not go on the check list: the ladder is out of service, nobody has to look
 * at its rungs before a repair. Defects that were seen are still listed.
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

    /** Function/lubrication items nobody could judge by camera: for a person, not a reason against OK. */
    public static boolean leftToPerson(ItemResult r) {
        return r.status() == Status.NOT_CHECKED && r.item().personOnly() && Inspector.PERSON_ONLY.equals(r.remark());
    }

    public static Outcome decide(List<ItemResult> items, List<String> generalIssues) {
        return decide(items, generalIssues, false);
    }

    public static Outcome decide(List<ItemResult> items, List<String> generalIssues, boolean outOfService) {
        return decide(items, generalIssues, outOfService, Config.Stufe.STRENG);
    }

    /**
     * PRAXIS: an item that is not a hard defect keeps the ladder from OK only if it is suspected,
     * concerns the label (Z3: is the ladder inspected at all?) or the tag (A1). The rest are hints
     * (LadderResult.hints), shown in PDF and Telegram but not a reason against OK.
     */
    static boolean blocks(ItemResult r, Config.Stufe stufe) {
        return stufe == Config.Stufe.STRENG
                // a suspected defect of a hard item (a soft defect itself is only a hint here)
                || (r.suspected() && r.item().phase() == quadcon.protocol.model.Phase.HARD)
                || r.item().origin() == quadcon.protocol.model.Origin.LABEL
                || notLookedAt(r)
                || (r.item() == CheckItem.PLACEMENT_ANGLE && r.status() == Status.NOT_CHECKED
                    && PlacementRules.NO_ANGLE.equals(r.remark()));
    }

    /**
     * A hard camera item for which no finding was delivered at all: the visual check did not run.
     * Without this, a ladder with only its label read would be OK in PRAXIS. The leaning angle is
     * a core state of the course: a known leaning ladder without a measured angle stops an OK as
     * well (above). With the type unknown it is a hint: a leaning ladder whose type neither label
     * nor photos settle could then be OK without an angle (photo pipeline only; the patrol measures it).
     */
    static boolean notLookedAt(ItemResult r) {
        return r.status() == Status.NOT_CHECKED && r.item().phase() == quadcon.protocol.model.Phase.HARD
                && r.item().origin() == quadcon.protocol.model.Origin.DETECTION
                && ItemEvaluator.NO_FINDING.equals(r.remark());
    }

    public static Outcome decide(List<ItemResult> items, List<String> generalIssues, boolean outOfService,
                                 Config.Stufe stufe) {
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
            } else if ((r.status() == Status.DEFECT
                    || (r.status() == Status.NOT_CHECKED && !outOfService && !leftToPerson(r)))
                    && blocks(r, stufe)) {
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
