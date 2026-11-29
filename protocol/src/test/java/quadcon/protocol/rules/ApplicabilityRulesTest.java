package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static quadcon.protocol.model.Applicability.APPLICABLE;
import static quadcon.protocol.model.Applicability.NOT_APPLICABLE;
import static quadcon.protocol.model.Applicability.UNKNOWN;

import org.junit.jupiter.api.Test;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderProfile;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;

class ApplicabilityRulesTest {

    private static LadderProfile type(LadderType t) {
        return new LadderProfile(t, Material.ALUMINIUM, null, false, false);
    }

    @Test
    void unknownProfileNeverMakesAnItemNotApplicable() {
        for (CheckItem item : CheckItem.values()) {
            if (item.applies() == quadcon.protocol.model.Applies.REPORTED_ONLY) {
                continue;   // e.g. OUT_OF_USE_TAG: only exists when a detector reports it, not a profile question
            }
            var a = ApplicabilityRules.of(item, LadderProfile.unknown());
            assertEquals(true, a == APPLICABLE || a == UNKNOWN, item.name() + " -> " + a);
        }
    }

    @Test
    void spreaderOnlyForStandingTypes() {
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(LadderType.STEPLADDER)));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(LadderType.PLATFORM_LADDER)));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(LadderType.MULTIPURPOSE_LADDER)));
        assertEquals(NOT_APPLICABLE, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(LadderType.LEANING_LADDER)));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(LadderType.OTHER)));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, type(null)));
    }

    @Test
    void angleOnlyForLeaningTypes() {
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, type(LadderType.LEANING_LADDER)));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, type(LadderType.MULTIPURPOSE_LADDER)));
        assertEquals(NOT_APPLICABLE, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, type(LadderType.STEPLADDER)));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, type(null)));
    }

    @Test
    void fittingsNotForSinglePieceLeaningLadder() {
        assertEquals(NOT_APPLICABLE, ApplicabilityRules.of(CheckItem.FITTINGS_FUNCTION, type(LadderType.LEANING_LADDER)));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.FITTINGS_FUNCTION, type(LadderType.STEPLADDER)));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.FITTINGS_FUNCTION, type(null)));
    }

    @Test
    void woodProtectionOnlyForWood() {
        var wood = new LadderProfile(LadderType.STEPLADDER, Material.WOOD, null, false, false);
        var noMaterial = new LadderProfile(LadderType.STEPLADDER, null, null, false, false);
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.RAILS_WOOD_PROTECTION, wood));
        assertEquals(NOT_APPLICABLE, ApplicabilityRules.of(CheckItem.RAILS_WOOD_PROTECTION, type(LadderType.STEPLADDER)));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.RAILS_WOOD_PROTECTION, noMaterial));
    }

    @Test
    void wheelsAndAccessoriesNeedExplicitFlag() {
        var unknownFlags = new LadderProfile(LadderType.STEPLADDER, Material.ALUMINIUM, null, null, null);
        var withFlags = new LadderProfile(LadderType.STEPLADDER, Material.ALUMINIUM, null, true, true);
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.FEET_FUNCTION, unknownFlags));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.ACCESSORIES_COMPLETE, unknownFlags));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.FEET_FUNCTION, withFlags));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.ACCESSORIES_COMPLETE, withFlags));
        assertEquals(NOT_APPLICABLE, ApplicabilityRules.of(CheckItem.FEET_FUNCTION, type(LadderType.STEPLADDER)));
    }

    /** Type and material only guessed from a photo (not read from the label). */
    private static LadderProfile seen(LadderType t, Material m) {
        return new LadderProfile(t, m, null, false, false, false, false);
    }

    @Test
    void typeSeenOnlyInPhotoNeverRemovesAnItem() {
        // Real case: a collapsed wooden stepladder was classified as LEANING_LADDER (0.9).
        var leaning = seen(LadderType.LEANING_LADDER, Material.ALUMINIUM);
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, leaning));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.SPREADER_COMPLETE, leaning));
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.FITTINGS_FUNCTION, leaning));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, leaning));
        // The other way round: a leaning ladder seen as stepladder keeps its angle check.
        var step = seen(LadderType.STEPLADDER, Material.ALUMINIUM);
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.PLACEMENT_ANGLE, step));
        assertEquals(APPLICABLE, ApplicabilityRules.of(CheckItem.SPREADER_FUNCTION, step));
        // A wooden ladder seen as aluminium keeps its wood protection check.
        assertEquals(UNKNOWN, ApplicabilityRules.of(CheckItem.RAILS_WOOD_PROTECTION, step));
    }

    @Test
    void unknownProfileStaysUnknownWithoutLabel() {
        for (CheckItem item : CheckItem.values()) {
            for (LadderType t : LadderType.values()) {
                var a = ApplicabilityRules.of(item, seen(t, Material.ALUMINIUM));
                boolean flagItem = item.applies().name().endsWith("_ONLY") && !item.applies().name().equals("WOOD_ONLY");
                if (!flagItem) {
                    assertEquals(true, a != NOT_APPLICABLE, item.name() + " / " + t + " -> " + a);
                }
            }
        }
    }
}
