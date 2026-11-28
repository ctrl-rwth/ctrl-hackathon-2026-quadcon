package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;

import org.junit.jupiter.api.Test;
import quadcon.protocol.input.PlacementData;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.TreadType;

class PlacementRulesTest {

    private static Status angle(Double a, Double sigma, TreadType tread) {
        return PlacementRules.angle(new PlacementData(a, sigma, false, 0.9, PHOTO), Applicability.APPLICABLE, tread)
                .status();
    }

    @Test
    void stepsRange() {
        assertEquals(Status.OK, angle(65.0, 1.0, TreadType.STEPS));
        assertEquals(Status.OK, angle(62.0, 1.0, TreadType.STEPS));   // 60..64 inside
        assertEquals(Status.OK, angle(68.0, 1.0, TreadType.STEPS));   // 66..70 inside (boundary)
        assertEquals(Status.NOT_CHECKED, angle(69.0, 1.0, TreadType.STEPS)); // 67..71 crosses 70
        assertEquals(Status.DEFECT, angle(73.0, 1.0, TreadType.STEPS));      // 71..75 fully above
        assertEquals(Status.DEFECT, angle(55.0, 1.0, TreadType.STEPS));      // too flat
    }

    @Test
    void rungsRange() {
        assertEquals(Status.OK, angle(70.0, 1.0, TreadType.RUNGS));
        assertEquals(Status.DEFECT, angle(78.0, 1.0, TreadType.RUNGS));
        assertEquals(Status.DEFECT, angle(60.0, 1.0, TreadType.RUNGS));
        assertEquals(Status.NOT_CHECKED, angle(66.0, 1.0, TreadType.RUNGS)); // 64..68 crosses 65
    }

    @Test
    void unknownTreadIsConservative() {
        assertEquals(Status.OK, angle(67.5, 1.0, null));          // 65.5..69.5 inside 65..70
        assertEquals(Status.NOT_CHECKED, angle(73.0, 1.0, null)); // fine for rungs, too steep for steps
        assertEquals(Status.NOT_CHECKED, angle(62.0, 1.0, null)); // fine for steps, too flat for rungs
        assertEquals(Status.DEFECT, angle(80.0, 1.0, null));      // too steep for both
        assertEquals(Status.DEFECT, angle(55.0, 1.0, null));      // too flat for both
    }

    @Test
    void largeUncertaintyIsUnclear() {
        assertEquals(Status.NOT_CHECKED, angle(65.0, 5.0, TreadType.STEPS));
    }

    @Test
    void missingSigmaIsNeverOkButCanBeDefect() {
        assertEquals(Status.NOT_CHECKED, angle(65.0, null, TreadType.STEPS));
        assertEquals(Status.NOT_CHECKED, angle(65.0, -1.0, TreadType.STEPS));
        assertEquals(Status.DEFECT, angle(80.0, null, TreadType.STEPS));
    }

    @Test
    void implausibleOrMissingAngle() {
        assertEquals(Status.NOT_CHECKED, angle(null, 1.0, TreadType.STEPS));
        assertEquals(Status.NOT_CHECKED, angle(0.0, 1.0, TreadType.STEPS));
        assertEquals(Status.NOT_CHECKED, angle(95.0, 1.0, TreadType.STEPS));
        assertEquals(Status.NOT_CHECKED,
                PlacementRules.angle(null, Applicability.APPLICABLE, TreadType.STEPS).status());
    }

    @Test
    void angleNeedsPhotoForOk() {
        var p = new PlacementData(65.0, 1.0, false, 0.9, null);
        assertEquals(Status.NOT_CHECKED, PlacementRules.angle(p, Applicability.APPLICABLE, TreadType.STEPS).status());
    }

    @Test
    void angleTypeFilter() {
        var p = new PlacementData(65.0, 1.0, false, 0.9, PHOTO);
        assertEquals(Status.NOT_APPLICABLE, PlacementRules.angle(p, Applicability.NOT_APPLICABLE, null).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.angle(p, Applicability.UNKNOWN, null).status());
    }

    @Test
    void remarkSaysSteepOrFlat() {
        var steep = PlacementRules.angle(new PlacementData(80.0, 1.0, false, 0.9, PHOTO),
                Applicability.APPLICABLE, TreadType.RUNGS);
        assertTrue(steep.remark().startsWith("zu steil"), steep.remark());
        var flat = PlacementRules.angle(new PlacementData(50.0, 1.0, false, 0.9, PHOTO),
                Applicability.APPLICABLE, TreadType.RUNGS);
        assertTrue(flat.remark().startsWith("zu flach"), flat.remark());
    }

    @Test
    void ground() {
        assertEquals(Status.DEFECT, PlacementRules.ground(new PlacementData(null, null, true, 0.9, PHOTO), CONFIG).status());
        assertEquals(Status.OK, PlacementRules.ground(new PlacementData(null, null, false, 0.9, PHOTO), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(new PlacementData(null, null, true, 0.5, PHOTO), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(new PlacementData(null, null, false, 0.5, PHOTO), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(new PlacementData(null, null, false, null, PHOTO), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(new PlacementData(null, null, null, 0.9, PHOTO), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(new PlacementData(null, null, false, 0.9, null), CONFIG).status());
        assertEquals(Status.NOT_CHECKED, PlacementRules.ground(null, CONFIG).status());
    }
}
