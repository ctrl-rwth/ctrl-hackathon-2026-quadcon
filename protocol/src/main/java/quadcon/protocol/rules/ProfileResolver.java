package quadcon.protocol.rules;

import java.util.ArrayList;
import java.util.List;
import quadcon.protocol.input.DetectionData;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.model.GermanLabeled;
import quadcon.protocol.model.LadderProfile;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/**
 * Combines label (VLM) and detection (ML) into one profile.
 * A value counts only with enough confidence. If both sources disagree, the value is unknown
 * and an issue is added (forces at least PLEASE_CHECK).
 */
public final class ProfileResolver {

    private ProfileResolver() {
    }

    public record Result(LadderProfile profile, List<String> issues) {
    }

    public static Result resolve(LabelData label, DetectionData det, Config c) {
        List<String> issues = new ArrayList<>();
        boolean labelOk = label != null && c.confident(label.masterConfidence());

        LadderType type = combine("Leitertyp",
                labelOk ? label.type() : null,
                det != null && c.confident(det.typeConfidence()) ? det.type() : null,
                issues);
        Material material = combine("Werkstoff",
                labelOk ? label.material() : null,
                det != null && c.confident(det.materialConfidence()) ? det.material() : null,
                issues);
        TreadType tread = combine("Stufen/Sprossen",
                labelOk ? label.tread() : null,
                det != null && c.confident(det.treadConfidence()) ? det.tread() : null,
                issues);
        Boolean wheels = det == null ? null : det.hasWheels();
        Boolean accessories = det == null ? null : det.hasAccessories();

        return new Result(new LadderProfile(type, material, tread, wheels, accessories), issues);
    }

    private static <E extends GermanLabeled> E combine(String what, E fromLabel, E fromDetection, List<String> issues) {
        if (fromLabel != null && fromDetection != null && fromLabel != fromDetection) {
            issues.add(what + " widersprüchlich: Plakette " + fromLabel.german()
                    + ", Erkennung " + fromDetection.german());
            return null;
        }
        return fromLabel != null ? fromLabel : fromDetection;
    }
}
