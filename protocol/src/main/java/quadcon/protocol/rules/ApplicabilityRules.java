package quadcon.protocol.rules;

import static quadcon.protocol.model.Applicability.APPLICABLE;
import static quadcon.protocol.model.Applicability.NOT_APPLICABLE;
import static quadcon.protocol.model.Applicability.UNKNOWN;

import java.util.EnumSet;
import java.util.Set;
import quadcon.protocol.model.Applicability;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderProfile;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;

/**
 * Type filter, leiterpruefung_entscheidungslogik.md section 5.
 * Rule: if the information needed to decide is missing, the result is UNKNOWN (= item unclear),
 * never NOT_APPLICABLE. Only positive knowledge can remove an item.
 */
public final class ApplicabilityRules {

    private static final Set<LadderType> SPREADER_TYPES = EnumSet.of(
            LadderType.STEPLADDER, LadderType.PLATFORM_LADDER, LadderType.MULTIPURPOSE_LADDER);

    /** Single-piece leaning ladders have no hinges, locks or hooks. Everything else may have fittings. */
    private static final Set<LadderType> NO_FITTINGS_TYPES = EnumSet.of(LadderType.LEANING_LADDER);

    /** Types that are used leaning against a wall, so the angle matters. Multipurpose: may be used so. */
    private static final Set<LadderType> LEANING_TYPES = EnumSet.of(
            LadderType.LEANING_LADDER, LadderType.EXTENSION_LADDER, LadderType.ROPE_LADDER,
            LadderType.SECTION_LADDER, LadderType.MULTIPURPOSE_LADDER);

    private ApplicabilityRules() {
    }

    public static Applicability of(CheckItem item, LadderProfile p) {
        Applicability a = fromProfile(item, p);
        if (a != NOT_APPLICABLE) {
            return a;
        }
        // Only a value read from the label may remove an item; a type or material guessed from a
        // photo can be wrong (stepladder seen as leaning ladder), so the item stays open.
        return switch (item.applies()) {
            case WOOD_ONLY -> p.materialFromLabel() ? NOT_APPLICABLE : UNKNOWN;
            case SPREADER_TYPES, FITTINGS_TYPES, LEANING_TYPES -> p.typeFromLabel() ? NOT_APPLICABLE : UNKNOWN;
            default -> NOT_APPLICABLE;
        };
    }

    private static Applicability fromProfile(CheckItem item, LadderProfile p) {
        LadderType type = p.type();
        boolean typeKnown = type != null && type != LadderType.OTHER;
        return switch (item.applies()) {
            case ALWAYS -> APPLICABLE;
            case WOOD_ONLY -> p.material() == null ? UNKNOWN
                    : p.material() == Material.WOOD ? APPLICABLE : NOT_APPLICABLE;
            case SPREADER_TYPES -> !typeKnown ? UNKNOWN
                    : SPREADER_TYPES.contains(type) ? APPLICABLE : NOT_APPLICABLE;
            case FITTINGS_TYPES -> !typeKnown ? UNKNOWN
                    : NO_FITTINGS_TYPES.contains(type) ? NOT_APPLICABLE : APPLICABLE;
            case WHEELED_ONLY -> fromFlag(p.hasWheels());
            case ACCESSORIES_ONLY -> fromFlag(p.hasAccessories());
            case LEANING_TYPES -> !typeKnown ? UNKNOWN
                    : LEANING_TYPES.contains(type) ? APPLICABLE : NOT_APPLICABLE;
            case REPORTED_ONLY -> NOT_APPLICABLE;   // a reported DEFECT is handled before this is looked at
        };
    }

    private static Applicability fromFlag(Boolean flag) {
        if (flag == null) {
            return UNKNOWN;
        }
        return flag ? APPLICABLE : NOT_APPLICABLE;
    }
}
