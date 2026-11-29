package quadcon.protocol.output;

import java.nio.file.Path;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import quadcon.protocol.input.DetectionData;
import quadcon.protocol.input.Finding;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.Observation;
import quadcon.protocol.input.PlacementData;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderProfile;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.Origin;
import quadcon.protocol.model.TreadType;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.ApplicabilityRules;
import quadcon.protocol.rules.Config;
import quadcon.protocol.rules.Inspector;
import quadcon.protocol.rules.LadderResult;

/** Real LadderResults (built through the Inspector) for output tests. */
final class OutputTestData {

    static final Config CONFIG = Config.defaults(LocalDate.of(2026, 11, 28)).withStufe(Config.Stufe.STRENG);

    private OutputTestData() {
    }

    /** Ladder tagged "do not use": label read, damage check skipped (no observations). */
    static LadderResult tagged(Path photo) {
        LabelData label = new LabelData(true, true, 0.95, photo, "LE734255", "LE734255", "Layher", LadderType.STEPLADDER,
                Material.ALUMINIUM, TreadType.STEPS, 10, 2.5, "1043.010", false, 2027, 4);
        LadderInput in = new LadderInput(Path.of("ladder.json"),
                OffsetDateTime.of(2026, 11, 28, 10, 0, 0, 0, ZoneOffset.ofHours(1)),
                photo, label, null, null, new quadcon.protocol.input.TagData(0.83, photo), List.of(), List.of());
        LadderResult r = new Inspector(CONFIG).inspect(in, "LE734255", List.of());
        if (!r.outOfService() || r.verdict() != Verdict.NOT_OK) {
            throw new IllegalStateException("test data broken: tagged ladder gave " + r.verdict());
        }
        return r;
    }

    static LadderResult result(Verdict wanted) {
        return result(wanted, Path.of("/photos/evidence.jpg"));
    }

    /** @param photo used for every photo field; may point to a real image for PDF tests */
    static LadderResult result(Verdict wanted, Path photo) {
        LadderType type = LadderType.STEPLADDER;
        LabelData label = new LabelData(true, true, 0.95, photo, "LE734255", "LE734255", "Layher", type,
                Material.ALUMINIUM, TreadType.STEPS, 10, 2.5, "1043.010", false, 2027, 4);
        DetectionData det = new DetectionData(type, 0.95, Material.ALUMINIUM, 0.9, TreadType.STEPS, 0.9, false, false);
        PlacementData placement = new PlacementData(null, null, false, 0.95, photo);
        var profile = new LadderProfile(type, Material.ALUMINIUM, TreadType.STEPS, false, false);

        List<Observation> obs = new ArrayList<>();
        for (CheckItem item : CheckItem.values()) {
            if (item.origin() != Origin.DETECTION
                    || ApplicabilityRules.of(item, profile) != Applicability.APPLICABLE) {
                continue;
            }
            if (wanted == Verdict.NOT_OK && item == CheckItem.SPREADER_FUNCTION) {
                obs.add(new Observation(item, Finding.DEFECT, 0.91, "Spreizgurt lose; nicht gespannt", photo));
            } else if (wanted == Verdict.PLEASE_CHECK && item == CheckItem.FITTINGS_LUBRICATION) {
                obs.add(new Observation(item, Finding.UNCLEAR, 0.4, "per Kamera kaum beurteilbar", photo));
            } else {
                obs.add(new Observation(item, Finding.OK, 0.95, null, photo));
            }
        }
        List<String> issues = wanted == Verdict.PLEASE_CHECK ? List.of("=Formel-Test") : List.of();
        LadderInput in = new LadderInput(Path.of("ladder.json"),
                OffsetDateTime.of(2026, 11, 28, 10, 0, 0, 0, ZoneOffset.ofHours(1)),
                photo, label, det, placement, new quadcon.protocol.input.TagData(0.0, photo), obs, issues);
        LadderResult r = new Inspector(CONFIG).inspect(in, "LE734255", List.of());
        if (r.verdict() != wanted) {
            throw new IllegalStateException("test data broken: wanted " + wanted + ", got " + r.verdict());
        }
        return r;
    }
}
