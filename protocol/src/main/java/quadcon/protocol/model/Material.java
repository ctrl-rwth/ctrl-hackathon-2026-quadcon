package quadcon.protocol.model;

import java.util.Optional;

/** "Werkstoff der Leiter" from page 1 of the form. */
public enum Material implements GermanLabeled {
    ALUMINIUM("Aluminium"),
    STEEL("Stahl"),
    PLASTIC("Kunststoff"),
    STAINLESS_STEEL("Edelstahl"),
    WOOD("Holz");

    private final String german;

    Material(String german) {
        this.german = german;
    }

    @Override
    public String german() {
        return german;
    }

    /** Accepts the enum name or the German name, case-insensitive. Anything else is empty. */
    public static Optional<Material> parse(String text) {
        return GermanLabeled.parse(values(), text);
    }
}
