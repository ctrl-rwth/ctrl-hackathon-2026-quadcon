package quadcon.protocol.model;

/**
 * What we know about the ladder after combining label and detection.
 * Every field may be null = unknown. Unknown never makes an item "not applicable".
 */
public record LadderProfile(
        LadderType type,
        Material material,
        TreadType tread,
        Boolean hasWheels,
        Boolean hasAccessories) {

    public static LadderProfile unknown() {
        return new LadderProfile(null, null, null, null, null);
    }
}
