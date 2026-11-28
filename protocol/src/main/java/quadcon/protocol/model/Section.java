package quadcon.protocol.model;

/**
 * Sections of the nesseler ladder checklist (pages 2-3, sections 1-7),
 * plus sections the form lacks: extra DGUV points, inspection label and placement.
 * Section 8 (result) is the verdict and is not a check section.
 */
public enum Section {
    RAILS("1", "Holme"),
    RUNGS("2", "Sprossen/Stufen/Plattform"),
    SPREADER("3", "Spreizsicherung"),
    FITTINGS("4", "Beschlagteile"),
    FEET("5", "Leiter-/Trittfüße/Rollen"),
    ACCESSORIES("6", "Zubehör (z.B. Holmverlängerung, Fußverbreiterung, Wandabstützung)"),
    MARKING("7", "Kennzeichnung"),
    EXTRA("Z", "Zusatzpunkte (DGUV Information 208-016)"),
    LABEL("Z3", "Prüfplakette"),
    PLACEMENT("S", "Standort"),
    OUT_OF_SERVICE("A", "Außerbetriebnahme");

    private final String code;
    private final String label;

    Section(String code, String label) {
        this.code = code;
        this.label = label;
    }

    /** Section number as on the form ("1".."7"), or our codes for the extra sections. */
    public String code() {
        return code;
    }

    /** German heading as printed on the form. */
    public String label() {
        return label;
    }

    /** True for sections 1-7, which exist on the nesseler form. */
    public boolean onForm() {
        return ordinal() <= MARKING.ordinal();
    }
}
