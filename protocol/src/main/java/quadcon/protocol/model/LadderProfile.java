package quadcon.protocol.model;

/**
 * What we know about the ladder after combining label and detection.
 * Every field may be null = unknown. Unknown never makes an item "not applicable".
 *
 * <p>{@code typeFromLabel} / {@code materialFromLabel}: the value was read from the label (or the
 * catalog behind it), not only guessed from a photo. Only such a value may remove check items:
 * the visual model once called a collapsed stepladder a leaning ladder with confidence 0.9, which
 * would have dropped the spreader check (and, the other way round, the leaning angle).
 */
public record LadderProfile(
        LadderType type,
        Material material,
        TreadType tread,
        Boolean hasWheels,
        Boolean hasAccessories,
        boolean typeFromLabel,
        boolean materialFromLabel) {

    /** Profile whose type and material count as confirmed (tests, fixed data). */
    public LadderProfile(LadderType type, Material material, TreadType tread, Boolean hasWheels,
                         Boolean hasAccessories) {
        this(type, material, tread, hasWheels, hasAccessories, true, true);
    }

    public static LadderProfile unknown() {
        return new LadderProfile(null, null, null, null, null, false, false);
    }
}
