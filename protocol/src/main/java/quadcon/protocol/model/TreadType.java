package quadcon.protocol.model;

import java.util.Optional;

/** Steps or rungs. Determines the allowed angle range for leaning ladders (DGUV 208-016). */
public enum TreadType implements GermanLabeled {
    STEPS("Stufen"),
    RUNGS("Sprossen");

    private final String german;

    TreadType(String german) {
        this.german = german;
    }

    @Override
    public String german() {
        return german;
    }

    /** Accepts the enum name or the German name, case-insensitive. Anything else is empty. */
    public static Optional<TreadType> parse(String text) {
        return GermanLabeled.parse(values(), text);
    }
}
