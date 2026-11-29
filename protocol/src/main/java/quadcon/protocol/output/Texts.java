package quadcon.protocol.output;

import java.util.ArrayList;
import java.util.List;
import quadcon.protocol.model.GermanLabeled;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.Fmt;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/** German texts shared by CSV, PDF and Telegram, so all outputs say the same thing. */
public final class Texts {

    public static final String DISCLAIMER = "Automatisches Screening durch Roboter. Ersetzt nicht die Prüfung "
            + "durch eine zur Prüfung befähigte Person (TRBS 2121 Teil 2, TRBS 1203).";

    private Texts() {
    }

    /** Matches the boxes of section 8 of the nesseler form. */
    public static String verdict(Verdict v) {
        return switch (v) {
            case OK -> "Leiter i. O. und verwendungsfähig (kein Mangel erkannt)";
            case NOT_OK -> "Leiter sofort aussondern (nicht verwenden)";
            case PLEASE_CHECK -> "Bitte prüfen";
        };
    }

    public static String verdictShort(Verdict v) {
        return switch (v) {
            case OK -> "OK";
            case NOT_OK -> "NICHT OK";
            case PLEASE_CHECK -> "BITTE PRÜFEN";
        };
    }

    /** OK with points the camera could not see is a visual screening without findings, not more. */
    public static String verdict(LadderResult r) {
        if (r.verdict() == Verdict.OK && !r.hints().isEmpty()) {
            return "Leiter i. O. und verwendungsfähig (Sichtprüfung ohne erkennbaren Mangel, "
                    + r.hints().size() + " Punkte nicht einsehbar)";
        }
        return verdict(r.verdict());
    }

    /** Short status for the narrow form column. */
    public static String statusShort(Status s) {
        return switch (s) {
            case OK -> "i.O.";
            case DEFECT -> "Mangel";
            case NOT_CHECKED -> "offen";
            case NOT_APPLICABLE -> "entfällt";
        };
    }

    public static String german(GermanLabeled value) {
        return value == null ? "unbekannt" : value.german();
    }

    /** "3.2 Spreizsicherung: Funktionsfähigkeit – Gurt lose (0,91)". */
    public static String describe(ItemResult r) {
        StringBuilder sb = new StringBuilder();
        sb.append(r.item().number()).append(' ').append(r.item().section().label())
                .append(": ").append(r.item().label());
        if (r.remark() != null && !r.remark().isBlank()) {
            sb.append(" – ").append(r.remark());
        }
        if (r.confidence() != null) {
            sb.append(" (").append(Fmt.conf(r.confidence())).append(')');
        }
        return sb.toString();
    }

    /** Reasons, check list and general issues as lines, in this order. */
    public static List<String> findings(LadderResult r) {
        List<String> lines = new ArrayList<>();
        for (ItemResult i : r.reasons()) {
            lines.add("MANGEL " + describe(i));
        }
        for (ItemResult i : r.openItems()) {
            lines.add((i.status() == Status.DEFECT ? "HINWEIS " : "OFFEN ") + describe(i));
        }
        for (String issue : r.issues()) {
            lines.add("HINWEIS " + issue);
        }
        for (ItemResult i : r.hints()) {
            lines.add("NICHT EINSEHBAR " + describe(i));
        }
        return lines;
    }
}
