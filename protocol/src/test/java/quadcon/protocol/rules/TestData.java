package quadcon.protocol.rules;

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
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.Origin;
import quadcon.protocol.model.TreadType;

/** Builders for rule tests. The default ladder is a flawless aluminium stepladder. */
final class TestData {

    static final LocalDate TODAY = LocalDate.of(2026, 11, 28);
    /** The rule tests check the strict level; PraxisTest checks the default. */
    static final Config CONFIG = Config.defaults(TODAY).withStufe(Config.Stufe.STRENG);
    static final Path PHOTO = Path.of("/photos/evidence.jpg");
    /** The tag detector looked and found nothing. */
    static final quadcon.protocol.input.TagData NO_TAG = new quadcon.protocol.input.TagData(0.0, PHOTO);

    private TestData() {
    }

    static LabelData label(LadderType type, Integer year, Integer month, Boolean gridEmpty) {
        return new LabelData(true, true, 0.95, PHOTO, "LE734255", "LE734255", "Layher",
                type, Material.ALUMINIUM, TreadType.STEPS, 10, 2.5, "1043.010", gridEmpty, year, month);
    }

    static LabelData goodLabel(LadderType type) {
        return label(type, 2027, 4, false);
    }

    static DetectionData detection(LadderType type) {
        return new DetectionData(type, 0.95, Material.ALUMINIUM, 0.9, TreadType.STEPS, 0.9, false, false);
    }

    static Observation obs(CheckItem item, Finding finding, double conf) {
        return new Observation(item, finding, conf, null, PHOTO);
    }

    /** OK observations for every detection item that applies to a flawless ladder of this type. */
    static List<Observation> allOk(LadderType type) {
        var profile = new quadcon.protocol.model.LadderProfile(type, Material.ALUMINIUM, TreadType.STEPS, false, false);
        List<Observation> list = new ArrayList<>();
        for (CheckItem item : CheckItem.values()) {
            if (item.origin() == Origin.DETECTION
                    && ApplicabilityRules.of(item, profile) == Applicability.APPLICABLE) {
                list.add(obs(item, Finding.OK, 0.95));
            }
        }
        return list;
    }

    static LadderInput input(LabelData label, DetectionData det, PlacementData placement, List<Observation> obs) {
        return new LadderInput(Path.of("ladder.json"),
                OffsetDateTime.of(2026, 11, 28, 10, 0, 0, 0, ZoneOffset.ofHours(1)),
                PHOTO, label, det, placement, NO_TAG, obs, List.of());
    }

    static PlacementData ground() {
        return new PlacementData(null, null, false, 0.95, PHOTO);
    }

    static PlacementData leaning(double angle, double sigma) {
        return new PlacementData(angle, sigma, false, 0.95, PHOTO);
    }

    /** Flawless stepladder: must be OK. */
    static LadderInput perfectStepladder() {
        return input(goodLabel(LadderType.STEPLADDER), detection(LadderType.STEPLADDER), ground(),
                allOk(LadderType.STEPLADDER));
    }

    /** Flawless leaning ladder with steps at 65 deg: must be OK. */
    static LadderInput perfectLeaningLadder() {
        return input(goodLabel(LadderType.LEANING_LADDER), detection(LadderType.LEANING_LADDER),
                leaning(65.0, 1.0), allOk(LadderType.LEANING_LADDER));
    }

    static List<Observation> replace(List<Observation> list, Observation replacement) {
        List<Observation> out = new ArrayList<>();
        for (Observation o : list) {
            if (o.item() != replacement.item()) {
                out.add(o);
            }
        }
        out.add(replacement);
        return out;
    }

    static List<Observation> without(List<Observation> list, CheckItem item) {
        return list.stream().filter(o -> o.item() != item).toList();
    }
}
