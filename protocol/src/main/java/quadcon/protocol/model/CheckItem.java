package quadcon.protocol.model;

import static quadcon.protocol.model.Phase.HARD;
import static quadcon.protocol.model.Phase.SOFT;

import java.util.Arrays;
import java.util.List;
import java.util.Optional;

/**
 * Catalog of all check items, following leiterpruefung_entscheidungslogik.md (section 4)
 * plus the placement section agreed with the team (S1, S2).
 *
 * <p>German labels are copied from the nesseler form so the site manager recognises them.
 * The enum name is the stable ID used in JSON and CSV.
 */
public enum CheckItem {
    // 1. Holme
    RAILS_DEFORMATION("1.1", Section.RAILS, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Verformung"),
    RAILS_DAMAGE("1.2", Section.RAILS, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Beschädigung (z.B. Risse)"),
    RAILS_SHARP_EDGES("1.3", Section.RAILS, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Scharfe Kanten, Splitter, Grat"),
    RAILS_WEAR("1.4", Section.RAILS, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Abnutzung"),
    RAILS_WOOD_PROTECTION("1.5", Section.RAILS, SOFT, Applies.WOOD_ONLY, Origin.DETECTION,
            "Schutzbehandlung (bei Holz)"),

    // 2. Sprossen/Stufen/Plattform
    RUNGS_DEFORMATION("2.1", Section.RUNGS, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Verformung"),
    RUNGS_DAMAGE("2.2", Section.RUNGS, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Beschädigung"),
    RUNGS_SHARP_EDGES("2.3", Section.RUNGS, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Scharfe Kanten, Splitter, Grat"),
    RUNGS_RAIL_JOINT("2.4", Section.RUNGS, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Verbindung zum Holm (z.B. Bördelung, Schraub-/Niet-Verbindung, Schweißnaht)"),
    RUNGS_WEAR("2.5", Section.RUNGS, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Abnutzung (z.B. Trittfläche, Plattformauflage)"),

    // 3. Spreizsicherung
    SPREADER_COMPLETE("3.1", Section.SPREADER, HARD, Applies.SPREADER_TYPES, Origin.DETECTION,
            "Vollständigkeit/Befestigung"),
    SPREADER_FUNCTION("3.2", Section.SPREADER, HARD, Applies.SPREADER_TYPES, Origin.DETECTION,
            "Funktionsfähigkeit"),
    SPREADER_DAMAGE("3.3", Section.SPREADER, HARD, Applies.SPREADER_TYPES, Origin.DETECTION,
            "Beschädigung"),

    // 4. Beschlagteile
    FITTINGS_DAMAGE_CORROSION("4.1", Section.FITTINGS, HARD, Applies.FITTINGS_TYPES, Origin.DETECTION,
            "Beschädigung/Korrosion"),
    FITTINGS_COMPLETE("4.2", Section.FITTINGS, HARD, Applies.FITTINGS_TYPES, Origin.DETECTION,
            "Vollständigkeit/Befestigung"),
    FITTINGS_FUNCTION("4.3", Section.FITTINGS, HARD, Applies.FITTINGS_TYPES, Origin.DETECTION,
            "Funktionsfähigkeit"),
    FITTINGS_WEAR("4.4", Section.FITTINGS, SOFT, Applies.FITTINGS_TYPES, Origin.DETECTION,
            "Abnutzung"),
    FITTINGS_LUBRICATION("4.5", Section.FITTINGS, SOFT, Applies.FITTINGS_TYPES, Origin.DETECTION,
            "Schmierung (mechanische Teile)"),

    // 5. Leiter-/Trittfüße/Rollen
    FEET_COMPLETE("5.1", Section.FEET, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Vollständigkeit/Befestigung"),
    FEET_WEAR_DAMAGE("5.2", Section.FEET, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Abnutzung/Beschädigung"),
    FEET_FUNCTION("5.3", Section.FEET, HARD, Applies.WHEELED_ONLY, Origin.DETECTION,
            "Funktionsfähigkeit"),

    // 6. Zubehör
    ACCESSORIES_COMPLETE("6.1", Section.ACCESSORIES, SOFT, Applies.ACCESSORIES_ONLY, Origin.DETECTION,
            "Vollständigkeit/Befestigung"),

    // 7. Kennzeichnung
    MARKING_INSTRUCTIONS("7.1", Section.MARKING, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Betriebsanleitung (z.B. Piktogramm)"),

    // Zusatzpunkte DGUV Information 208-016
    RAILS_NO_PATCH("Z1", Section.EXTRA, HARD, Applies.ALWAYS, Origin.DETECTION,
            "Keine Flickung oder Bandage am Holm"),
    NO_CONTAMINATION("Z2", Section.EXTRA, SOFT, Applies.ALWAYS, Origin.DETECTION,
            "Keine Verschmutzung (Öl, Farbe, Schmutz)"),
    // Lock tag on the ladder ("DO NOT USE"). Not from DGUV 208-016 and not on nesseler's form: a person
    // has taken the ladder out of use. Added on branch oguz/nav, 29 Nov; before that the tag was reported
    // on Z1. Hard: a reported tag is NOT_OK. CONFIRM with Paul and Mara (number, wording, hard or soft).
    OUT_OF_USE_TAG("Z4", Section.EXTRA, HARD, Applies.REPORTED_ONLY, Origin.DETECTION,
            "Keine Sperrkennzeichnung an der Leiter (z.B. DO NOT USE)"),

    // Z3 Prüfplakette, split into "readable" (soft) and "valid" (hard, agreed with the team)
    LABEL_PRESENT("Z3.1", Section.LABEL, SOFT, Applies.ALWAYS, Origin.LABEL,
            "Prüfplakette vorhanden und lesbar"),
    LABEL_VALID("Z3.2", Section.LABEL, HARD, Applies.ALWAYS, Origin.LABEL,
            "Prüfplakette gültig (Raster ausgefüllt, Prüftermin nicht überschritten)"),

    // Standort (not on the form, agreed with the team)
    PLACEMENT_ANGLE("S1", Section.PLACEMENT, HARD, Applies.LEANING_TYPES, Origin.PLACEMENT,
            "Anstellwinkel"),
    PLACEMENT_GROUND("S2", Section.PLACEMENT, HARD, Applies.ALWAYS, Origin.PLACEMENT,
            "Aufstellfläche (nicht auf Palette)"),
    // Außerbetriebnahme (not on the form): a ladder someone already took out of service with a
    // "do not use" tag. A tag found makes the ladder NOT_OK and its damage check is skipped.
    OUT_OF_SERVICE_TAG("A1", Section.OUT_OF_SERVICE, HARD, Applies.ALWAYS, Origin.TAG,
            "Keine Sperrkennzeichnung");

    private final String number;
    private final Section section;
    private final Phase phase;
    private final Applies applies;
    private final Origin origin;
    private final String label;

    CheckItem(String number, Section section, Phase phase, Applies applies, Origin origin, String label) {
        this.number = number;
        this.section = section;
        this.phase = phase;
        this.applies = applies;
        this.origin = origin;
        this.label = label;
    }

    /** Number as in the decision document, e.g. "3.2", "Z1", "S1". */
    public String number() {
        return number;
    }

    public Section section() {
        return section;
    }

    public Phase phase() {
        return phase;
    }

    public Applies applies() {
        return applies;
    }

    public Origin origin() {
        return origin;
    }

    /** German text as printed on the form. */
    public String label() {
        return label;
    }

    /** All items of one section, in form order. */
    public static List<CheckItem> of(Section section) {
        return Arrays.stream(values()).filter(i -> i.section == section).toList();
    }

    /**
     * Function and lubrication: they need hands, not a camera (ssp/checklist.py ROBOT_CANNOT).
     * Without a finding they are left to a competent person and do not stop an OK
     * (team decision 29 Nov 2026). A defect reported for them still counts.
     */
    public boolean personOnly() {
        return this == SPREADER_FUNCTION || this == FITTINGS_FUNCTION || this == FITTINGS_LUBRICATION
                || this == FEET_FUNCTION;
    }

    /**
     * Lookup by ID from external input. Unknown or null IDs return empty,
     * so callers can never accidentally map garbage to a real item.
     */
    public static Optional<CheckItem> fromId(String id) {
        if (id == null) {
            return Optional.empty();
        }
        String trimmed = id.trim();
        for (CheckItem item : values()) {
            if (item.name().equals(trimmed)) {
                return Optional.of(item);
            }
        }
        return Optional.empty();
    }
}
