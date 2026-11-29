package quadcon.protocol.rules;

import quadcon.protocol.input.PlacementData;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.TreadType;

/**
 * S1 angle and S2 ground (agreed with the team, both hard).
 *
 * <p>Angle from the floor, DGUV Information 208-016: steps 60-70 deg, rungs 65-75 deg.
 * We use the interval angle +/- 2 sigma:
 * fully inside the limits -> OK, fully outside -> DEFECT, crossing a limit -> unclear.
 * Unknown tread type: OK only inside 65-70 (both ranges), DEFECT only outside 60-75 (either range).
 */
public final class PlacementRules {

    /** Leaning ladder, but no angle: in PRAXIS this still stops an OK (Decision.blocks). */
    static final String NO_ANGLE = "kein Winkel gemessen";


    static final double STEPS_MIN = 60.0;
    static final double STEPS_MAX = 70.0;
    static final double RUNGS_MIN = 65.0;
    static final double RUNGS_MAX = 75.0;

    private PlacementRules() {
    }

    public static ItemResult angle(PlacementData p, Applicability applicability, TreadType tread) {
        CheckItem item = CheckItem.PLACEMENT_ANGLE;
        if (applicability == Applicability.NOT_APPLICABLE) {
            return ItemResult.notApplicable(item, "kein Anstellwinkel bei diesem Leitertyp");
        }
        if (applicability == Applicability.UNKNOWN) {
            return ItemResult.notChecked(item, "unklar, ob Anlegeleiter (Leitertyp unbekannt)");
        }
        if (p == null || p.angleDeg() == null) {
            return ItemResult.notChecked(item, NO_ANGLE);
        }
        double a = p.angleDeg();
        if (a <= 0.0 || a >= 90.0) {
            return new ItemResult(item, Status.NOT_CHECKED, null, "Winkel unplausibel: " + Fmt.deg(a), p.photo());
        }

        double okMin;
        double okMax;
        double defectMin;
        double defectMax;
        String rule;
        if (tread == TreadType.STEPS) {
            okMin = defectMin = STEPS_MIN;
            okMax = defectMax = STEPS_MAX;
            rule = "erlaubt 60–70° bei Stufen";
        } else if (tread == TreadType.RUNGS) {
            okMin = defectMin = RUNGS_MIN;
            okMax = defectMax = RUNGS_MAX;
            rule = "erlaubt 65–75° bei Sprossen";
        } else {
            okMin = RUNGS_MIN;
            okMax = STEPS_MAX;
            defectMin = STEPS_MIN;
            defectMax = RUNGS_MAX;
            rule = "Stufen/Sprossen unbekannt: sicher nur 65–70°";
        }

        Double sigma = p.angleSigmaDeg();
        boolean sigmaValid = sigma != null && sigma >= 0.0 && sigma < 45.0;
        double margin = sigmaValid ? 2.0 * sigma : 0.0;
        double lo = a - margin;
        double hi = a + margin;
        String measured = sigmaValid
                ? Fmt.deg(a) + " ± " + Fmt.deg(margin) + " (2σ)"
                : Fmt.deg(a) + " (Messunsicherheit fehlt)";

        if (hi < defectMin) {
            return new ItemResult(item, Status.DEFECT, null, "zu flach: " + measured + ", " + rule, p.photo());
        }
        if (lo > defectMax) {
            return new ItemResult(item, Status.DEFECT, null, "zu steil: " + measured + ", " + rule, p.photo());
        }
        if (!sigmaValid) {
            return ItemResult.suspect(item, null, measured + ", " + rule, p.photo());
        }
        if (lo >= okMin && hi <= okMax) {
            if (p.photo() == null) {
                return new ItemResult(item, Status.NOT_CHECKED, null, measured + ", kein Foto als Nachweis", null);
            }
            return new ItemResult(item, Status.OK, null, measured, p.photo());
        }
        return ItemResult.suspect(item, null, "Grenzfall: " + measured + ", " + rule, p.photo());
    }

    public static ItemResult ground(PlacementData p, Config c) {
        CheckItem item = CheckItem.PLACEMENT_GROUND;
        if (p == null || p.onPallet() == null) {
            return ItemResult.notChecked(item, "Aufstellfläche nicht erkannt");
        }
        Double conf = p.groundConfidence();
        if (!c.confident(conf)) {
            String what = p.onPallet() ? "Palette vermutet" : "keine Palette erkannt";
            return new ItemResult(item, Status.NOT_CHECKED, conf,
                    what + ", Konfidenz " + (conf == null ? "fehlt" : Fmt.conf(conf) + " < " + Fmt.conf(c.minConfidence())),
                    p.photo(), p.onPallet());
        }
        if (p.onPallet()) {
            return new ItemResult(item, Status.DEFECT, conf, "Leiter steht auf einer Palette", p.photo());
        }
        if (p.photo() == null) {
            return new ItemResult(item, Status.NOT_CHECKED, conf, "keine Palette erkannt, aber kein Foto als Nachweis", null);
        }
        return new ItemResult(item, Status.OK, conf, "keine Palette erkannt", p.photo());
    }
}
