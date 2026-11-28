package quadcon.protocol.model;

/** Type filter from leiterpruefung_entscheidungslogik.md, section 5: when does an item apply. */
public enum Applies {
    ALWAYS,
    /** 1.5: wooden ladders only. */
    WOOD_ONLY,
    /** 3.x: stepladders, platform ladders, multipurpose ladders. */
    SPREADER_TYPES,
    /** 4.x: ladders with hinges, locks, hooks or similar fittings. */
    FITTINGS_TYPES,
    /** 5.3: mobile ladders with wheels only. */
    WHEELED_ONLY,
    /** 6.1: ladders with accessories only. */
    ACCESSORIES_ONLY,
    /** S1: ladders that lean against something, where the angle matters. */
    LEANING_TYPES
}
