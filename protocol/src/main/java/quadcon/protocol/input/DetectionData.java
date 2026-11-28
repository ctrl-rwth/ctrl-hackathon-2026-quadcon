package quadcon.protocol.input;

import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/** The "detection" block: ladder-level facts from the ML model. Every field is null if missing or invalid. */
public record DetectionData(
        LadderType type,
        Double typeConfidence,
        Material material,
        Double materialConfidence,
        TreadType tread,
        Double treadConfidence,
        Boolean hasWheels,
        Boolean hasAccessories) {
}
