package quadcon.protocol.model;

/**
 * Phases from leiterpruefung_entscheidungslogik.md, section 2.
 * HARD: a defect makes the ladder NOT_OK. SOFT: a defect or unclear result goes to the check list.
 * Unclear results go to the check list in both phases.
 */
public enum Phase {
    HARD(1),
    SOFT(2);

    private final int number;

    Phase(int number) {
        this.number = number;
    }

    public int number() {
        return number;
    }
}
