package quadcon.protocol.model;

import java.util.Locale;
import java.util.Optional;

/** Enum with a German display name; shared strict parsing for external input. */
public interface GermanLabeled {

    String german();

    String name();

    /** Matches the enum name or the German name (case-insensitive, trimmed). Everything else is empty. */
    static <E extends GermanLabeled> Optional<E> parse(E[] values, String text) {
        if (text == null || text.isBlank()) {
            return Optional.empty();
        }
        String t = text.trim().toLowerCase(Locale.ROOT);
        for (E e : values) {
            if (e.name().toLowerCase(Locale.ROOT).equals(t) || e.german().toLowerCase(Locale.ROOT).equals(t)) {
                return Optional.of(e);
            }
        }
        return Optional.empty();
    }
}
