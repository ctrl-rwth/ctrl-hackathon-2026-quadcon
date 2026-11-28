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
}
