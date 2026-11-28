package quadcon.protocol.input;

import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.util.List;

/**
 * Everything read from one ladder JSON file. Blocks are null if missing or invalid.
 * issues lists every problem found while reading; each issue forces at least PLEASE_CHECK.
 */
public record LadderInput(
        Path sourceFile,
        OffsetDateTime inspectedAt,
        Path overviewPhoto,
        LabelData label,
        DetectionData detection,
        PlacementData placement,
        List<Observation> observations,
        List<String> issues) {

    public LadderInput {
        observations = List.copyOf(observations);
        issues = List.copyOf(issues);
    }
}
