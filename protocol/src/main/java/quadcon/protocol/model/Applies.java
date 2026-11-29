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
    LEANING_TYPES,
    /**
     * Z4 (lock tag): counts only when the detection reports it. No report means "nothing was reported",
     * not "checked and fine", so the row does not apply and opens nothing. A reported DEFECT still wins
     * (ItemEvaluator). Added on branch oguz/nav, 29 Nov. CONFIRM with Paul and Mara.
     */
    REPORTED_ONLY
}
