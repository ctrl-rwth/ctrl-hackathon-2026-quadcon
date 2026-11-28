package quadcon.protocol.input;

import java.nio.file.Path;

/**
 * The "placement" block. Every field is null if missing or invalid.
 *
 * @param angleDeg        angle between ladder and floor in degrees
 * @param angleSigmaDeg   standard deviation of the angle measurement in degrees
 * @param onPallet        ladder stands on a pallet
 * @param groundConfidence confidence of the pallet/ground detection, 0..1
 */
public record PlacementData(
        Double angleDeg,
        Double angleSigmaDeg,
        Boolean onPallet,
        Double groundConfidence,
        Path photo) {
}
