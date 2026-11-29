package quadcon.protocol.rules;

import java.util.ArrayList;
import java.util.List;
import quadcon.protocol.input.Observation;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

/**
 * Turns ML observations for one item into a status.
 *
 * <ul>
 *   <li>DEFECT needs confidence >= threshold. A photo is wanted but not required (safe direction).</li>
 *   <li>OK needs confidence >= threshold AND a photo as evidence.</li>
 *   <li>Everything else is NOT_CHECKED (= "unklar" in the decision document).</li>
 *   <li>Several observations: the worst one wins. A confident DEFECT always wins, even if the
 *       type filter says the item does not apply (then the type is probably wrong).</li>
 * </ul>
 */
public final class ItemEvaluator {

    /** Nobody looked at the item at all (as opposed to: looked, but could not tell). */
    public static final String NO_FINDING = "kein Befund von der Erkennung geliefert";

    private ItemEvaluator() {
    }

    public static ItemResult evaluate(CheckItem item, List<Observation> observations,
                                      Applicability applicability, Config config) {
        List<ItemResult> single = new ArrayList<>();
        for (Observation o : observations) {
            single.add(classify(item, o, config));
        }

        for (ItemResult r : single) {
            if (r.status() == Status.DEFECT) {
                return r;
            }
        }
        if (applicability == Applicability.NOT_APPLICABLE) {
            return ItemResult.notApplicable(item, item.applies() == quadcon.protocol.model.Applies.REPORTED_ONLY
                    ? "von der Erkennung nicht gemeldet" : "trifft auf diesen Leitertyp nicht zu");
        }
        // A suspected defect is not hidden behind "type unknown": otherwise an unknown type could
        // turn a suspicion into a mere hint (found 29 Nov on ladder 123, fittings 0.65).
        for (ItemResult r : single) {
            if (r.suspected()) {
                return r;
            }
        }
        if (applicability == Applicability.UNKNOWN) {
            return ItemResult.notChecked(item, "unklar, ob zutreffend (Leitertyp/Ausstattung unbekannt)");
        }
        if (single.isEmpty()) {
            return ItemResult.notChecked(item, NO_FINDING);
        }
        for (ItemResult r : single) {
            if (r.suspected()) {
                return r;                     // a suspected defect outranks "could not see"
            }
        }
        for (ItemResult r : single) {
            if (r.status() != Status.OK) {
                return r;
            }
        }
        // all OK: report the lowest confidence
        ItemResult weakest = single.get(0);
        for (ItemResult r : single) {
            if (r.confidence() < weakest.confidence()) {
                weakest = r;
            }
        }
        return weakest;
    }

    private static ItemResult classify(CheckItem item, Observation o, Config config) {
        String note = o.remark() == null ? "" : " (" + o.remark() + ")";
        if (o.finding() == null) {
            return new ItemResult(item, Status.NOT_CHECKED, o.confidence(), "Befund fehlt oder ungültig" + note, o.photo());
        }
        if (o.confidence() == null) {
            return new ItemResult(item, Status.NOT_CHECKED, null, "Konfidenz fehlt oder ungültig" + note, o.photo());
        }
        boolean confident = config.confident(o.confidence());
        String threshold = Fmt.conf(o.confidence()) + " < " + Fmt.conf(config.minConfidence());
        return switch (o.finding()) {
            case DEFECT -> confident
                    ? new ItemResult(item, Status.DEFECT, o.confidence(),
                            o.remark() == null ? "Mangel erkannt" : o.remark(), o.photo())
                    : ItemResult.suspect(item, o.confidence(), "Mangel vermutet, Konfidenz " + threshold + note, o.photo());
            case OK -> {
                if (!confident) {
                    yield new ItemResult(item, Status.NOT_CHECKED, o.confidence(),
                            "Konfidenz " + threshold + note, o.photo());
                }
                if (o.photo() == null) {
                    yield new ItemResult(item, Status.NOT_CHECKED, o.confidence(),
                            "kein Foto als Nachweis" + note, null);
                }
                yield new ItemResult(item, Status.OK, o.confidence(), o.remark(), o.photo());
            }
            case UNCLEAR -> new ItemResult(item, Status.NOT_CHECKED, o.confidence(),
                    "Erkennung unklar" + note, o.photo());
        };
    }
}
