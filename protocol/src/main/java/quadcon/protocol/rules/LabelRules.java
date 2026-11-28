package quadcon.protocol.rules;

import java.time.LocalDate;
import java.time.YearMonth;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

/**
 * Z3 inspection label.
 * Z3.1 (soft): label missing or unreadable -> check list (PLEASE_CHECK).
 * Z3.2 (hard, agreed with the team): empty grid or overdue -> NOT_OK.
 * The marked month itself still counts as valid (assumption from hackathon-context.md).
 */
public final class LabelRules {

    private LabelRules() {
    }

    public static ItemResult present(LabelData l, Config c) {
        CheckItem item = CheckItem.LABEL_PRESENT;
        if (l == null) {
            return ItemResult.notChecked(item, "keine Plakettendaten geliefert");
        }
        if (!c.confident(l.confidence())) {
            return new ItemResult(item, Status.NOT_CHECKED, l.confidence(),
                    "Plakette nicht sicher gelesen (Konfidenz " + confText(l.confidence(), c) + ")", l.photo());
        }
        if (Boolean.FALSE.equals(l.present())) {
            return new ItemResult(item, Status.DEFECT, l.confidence(), "keine Prüfplakette gefunden", l.photo());
        }
        if (Boolean.FALSE.equals(l.readable())) {
            return new ItemResult(item, Status.DEFECT, l.confidence(), "Prüfplakette unleserlich", l.photo());
        }
        if (!Boolean.TRUE.equals(l.readable())) {
            return new ItemResult(item, Status.NOT_CHECKED, l.confidence(), "Lesbarkeit nicht angegeben", l.photo());
        }
        if (l.photo() == null) {
            return new ItemResult(item, Status.NOT_CHECKED, l.confidence(), "kein Foto der Plakette als Nachweis", null);
        }
        return new ItemResult(item, Status.OK, l.confidence(), null, l.photo());
    }

    /**
     * @param present   result of {@link #present}; Z3.2 is only evaluated if Z3.1 is OK
     * @param reference date to compare against (later of run date and inspection date)
     */
    public static ItemResult valid(LabelData l, ItemResult present, LocalDate reference, Config c) {
        CheckItem item = CheckItem.LABEL_VALID;
        if (present.status() != Status.OK) {
            return ItemResult.notChecked(item, "Plakette nicht sicher gelesen, Gültigkeit nicht prüfbar");
        }
        Double conf = l.confidence();
        boolean hasDate = l.nextYear() != null || l.nextMonth() != null;

        if (Boolean.TRUE.equals(l.gridEmpty())) {
            if (hasDate) {
                return new ItemResult(item, Status.NOT_CHECKED, conf,
                        "widersprüchlich: Raster leer, aber Datum gelesen", l.photo());
            }
            return new ItemResult(item, Status.DEFECT, conf,
                    "Prüfraster leer, keine gültige Prüfung eingetragen", l.photo());
        }
        Integer year = normalizeYear(l.nextYear());
        if (year == null) {
            return new ItemResult(item, Status.NOT_CHECKED, conf, "Jahr der nächsten Prüfung nicht lesbar", l.photo());
        }
        if (year < 2000 || year > c.today().getYear() + c.maxYearsAhead()) {
            return new ItemResult(item, Status.NOT_CHECKED, conf,
                    "Jahr der nächsten Prüfung unplausibel: " + year, l.photo());
        }
        Integer month = l.nextMonth();
        if (month != null && (month < 1 || month > 12)) {
            return new ItemResult(item, Status.NOT_CHECKED, conf, "Monat ungültig: " + month, l.photo());
        }

        // Months that show any mark. An unclear marking may only decide in the safe direction:
        // overdue if ALL candidates are overdue, otherwise unclear, never valid.
        java.util.TreeSet<Integer> candidates = new java.util.TreeSet<>();
        for (Integer m : l.nextMonthCandidates()) {
            if (m == null || m < 1 || m > 12) {
                return new ItemResult(item, Status.NOT_CHECKED, conf, "Monatsmarkierung ungültig", l.photo());
            }
            candidates.add(m);
        }
        boolean ambiguous = (month == null && !candidates.isEmpty())
                || (month != null && !candidates.isEmpty() && !candidates.equals(java.util.Set.of(month)));
        if (ambiguous) {
            if (month != null) {
                candidates.add(month);
            }
            String list = candidates.stream().map(m -> String.format("%02d", m))
                    .collect(java.util.stream.Collectors.joining("/")) + "/" + year;
            if (YearMonth.of(year, candidates.last()).isBefore(YearMonth.from(reference))) {
                return new ItemResult(item, Status.DEFECT, conf,
                        "Prüfung überfällig (Markierung unklar: " + list + ", alle überfällig)", l.photo());
            }
            return new ItemResult(item, Status.NOT_CHECKED, conf, "Monatsmarkierung unklar: " + list, l.photo());
        }

        if (month == null) {
            if (year < reference.getYear()) {
                return new ItemResult(item, Status.DEFECT, conf,
                        "Prüfung überfällig (nächste Prüfung " + year + ")", l.photo());
            }
            return new ItemResult(item, Status.NOT_CHECKED, conf,
                    "Monat der nächsten Prüfung nicht lesbar (Jahr " + year + ")", l.photo());
        }
        YearMonth next = YearMonth.of(year, month);
        if (next.isBefore(YearMonth.from(reference))) {
            return new ItemResult(item, Status.DEFECT, conf, "Prüfung überfällig seit " + format(next), l.photo());
        }
        return new ItemResult(item, Status.OK, conf, "gültig bis " + format(next), l.photo());
    }

    /** Next inspection as "MM/yyyy" or "yyyy" for the form, or null if not plausible. */
    public static String nextInspectionText(LabelData l, Config c) {
        if (l == null || Boolean.TRUE.equals(l.gridEmpty())) {
            return null;
        }
        Integer year = normalizeYear(l.nextYear());
        if (year == null || year < 2000 || year > c.today().getYear() + c.maxYearsAhead()) {
            return null;
        }
        Integer month = l.nextMonth();
        boolean ambiguous = !l.nextMonthCandidates().isEmpty()
                && (month == null || !l.nextMonthCandidates().stream().allMatch(month::equals));
        if (month == null || ambiguous) {
            return String.valueOf(year);
        }
        if (month < 1 || month > 12) {
            return null;
        }
        return format(YearMonth.of(year, month));
    }

    /** Labels often show "26" for 2026. */
    static Integer normalizeYear(Integer year) {
        if (year == null) {
            return null;
        }
        if (year >= 0 && year <= 99) {
            return 2000 + year;
        }
        return year;
    }

    private static String format(YearMonth ym) {
        return String.format("%02d/%d", ym.getMonthValue(), ym.getYear());
    }

    private static String confText(Double conf, Config c) {
        return conf == null ? "fehlt" : Fmt.conf(conf) + " < " + Fmt.conf(c.minConfidence());
    }
}
