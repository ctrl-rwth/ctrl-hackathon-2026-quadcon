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
 */
public record Config(double minConfidence, int maxYearsAhead, LocalDate today) {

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
    }

    public static Config defaults(LocalDate today) {
        return new Config(DEFAULT_MIN_CONFIDENCE, DEFAULT_MAX_YEARS_AHEAD, today);
    }

    /** True only for a real confidence at or above the threshold. */
    public boolean confident(Double confidence) {
        return confidence != null && confidence >= minConfidence;
    }
}
