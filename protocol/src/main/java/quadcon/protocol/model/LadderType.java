package quadcon.protocol.model;

import java.util.Optional;

/** "Aufstiegsart" from page 1 of the form. */
public enum LadderType implements GermanLabeled {
    LEANING_LADDER("Anlegeleiter"),
    MULTIPURPOSE_LADDER("Mehrzweckleiter"),
    EXTENSION_LADDER("Schiebeleiter"),
    PLATFORM_LADDER("Podestleiter"),
    ROPE_LADDER("Seilzugleiter"),
    SECTION_LADDER("Steckleiter"),
    STEPLADDER("Stehleiter"),
    STEP_STOOL("Tritt"),
    OTHER("Sonstige");

    private final String german;

    LadderType(String german) {
        this.german = german;
    }

    @Override
    public String german() {
        return german;
    }

    /** Accepts the enum name or the German name, case-insensitive. Anything else is empty. */
    public static Optional<LadderType> parse(String text) {
        return GermanLabeled.parse(values(), text);
    }
}
