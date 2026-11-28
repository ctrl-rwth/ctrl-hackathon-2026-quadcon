package quadcon.protocol.input;

import java.util.Locale;
import java.util.Optional;

/** What the ML detection reports for one item. */
public enum Finding {
    OK,
    DEFECT,
    UNCLEAR;

    /** Strict parse: only the three names (case-insensitive). Everything else is empty. */
    public static Optional<Finding> parse(String text) {
        if (text == null) {
            return Optional.empty();
        }
        String t = text.trim().toUpperCase(Locale.ROOT);
        for (Finding f : values()) {
            if (f.name().equals(t)) {
                return Optional.of(f);
            }
        }
        return Optional.empty();
    }
}
