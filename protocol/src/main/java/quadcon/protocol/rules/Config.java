package quadcon.protocol.rules;

import java.time.LocalDate;
import java.util.Objects;

/**
 * Tunable parameters. Defaults are deliberately strict; thresholds are project assumptions
 * (leiterpruefung_entscheidungslogik.md: "Schwellwerte werden im Projekt festgelegt").
 *
 * @param minConfidence  below this, a result counts as unclear
 * @param maxYearsAhead  a next-inspection year further ahead than this is implausible
 * @param today          date of the run; overdue checks use the later of this and inspected_at
 * @param stufe          how much "could not see" counts (see Stufe)
 */
public record Config(double minConfidence, int maxYearsAhead, LocalDate today, Stufe stufe) {

    /**
     * STRENG: every item that was not positively checked keeps the ladder from OK.
     * PRAXIS (team decision 29 Nov 2026, default): only a defect, a suspected defect, a missing or
     * unreadable label and input problems keep it from OK; items the camera could not see are
     * listed as hints ("Sichtprüfung ohne erkennbaren Mangel, n Punkte nicht einsehbar").
     */
    public enum Stufe { STRENG, PRAXIS }

    public static final Stufe DEFAULT_STUFE = Stufe.PRAXIS;

    public Config(double minConfidence, int maxYearsAhead, LocalDate today) {
        this(minConfidence, maxYearsAhead, today, DEFAULT_STUFE);
    }

    public static final double DEFAULT_MIN_CONFIDENCE = 0.80;
    public static final int DEFAULT_MAX_YEARS_AHEAD = 3;

    public Config {
        if (!(minConfidence > 0.0 && minConfidence <= 1.0)) {
            throw new IllegalArgumentException("minConfidence must be in (0, 1], is " + minConfidence);
        }
        if (maxYearsAhead < 0) {
            throw new IllegalArgumentException("maxYearsAhead must be >= 0");
        }
        Objects.requireNonNull(today, "today");
        Objects.requireNonNull(stufe, "stufe");
    }

    public static Config defaults(LocalDate today) {
        return new Config(DEFAULT_MIN_CONFIDENCE, DEFAULT_MAX_YEARS_AHEAD, today);
    }

    public Config withStufe(Stufe s) {
        return new Config(minConfidence, maxYearsAhead, today, s);
    }

    /** True only for a real confidence at or above the threshold. */
    public boolean confident(Double confidence) {
        return confidence != null && confidence >= minConfidence;
    }
}
