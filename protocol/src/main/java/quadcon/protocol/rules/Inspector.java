package quadcon.protocol.rules;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.input.Observation;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderProfile;

/** Evaluates one ladder: every catalog item gets exactly one result, then the decision is made. */
public final class Inspector {

    private final Config config;

    public Inspector(Config config) {
        this.config = config;
    }

    public LadderResult inspect(LadderInput in, String ladderId, List<String> identityIssues) {
        List<String> issues = new ArrayList<>(in.issues());
        issues.addAll(identityIssues);

        ProfileResolver.Result pr = ProfileResolver.resolve(in.label(), in.detection(), config);
        issues.addAll(pr.issues());
        LadderProfile profile = pr.profile();

        Map<CheckItem, List<Observation>> byItem = new EnumMap<>(CheckItem.class);
        for (Observation o : in.observations()) {
            byItem.computeIfAbsent(o.item(), k -> new ArrayList<>()).add(o);
        }

        LocalDate reference = referenceDate(in);
        ItemResult labelPresent = LabelRules.present(in.label(), config);
        ItemResult tag = TagRules.evaluate(in.tag());
        boolean outOfService = TagRules.outOfService(tag);

        List<ItemResult> items = new ArrayList<>();
        for (CheckItem item : CheckItem.values()) {
            ItemResult r = switch (item) {
                case LABEL_PRESENT -> labelPresent;
                case LABEL_VALID -> LabelRules.valid(in.label(), labelPresent, reference, config);
                case PLACEMENT_ANGLE -> PlacementRules.angle(in.placement(),
                        ApplicabilityRules.of(item, profile), profile.tread());
                case PLACEMENT_GROUND -> PlacementRules.ground(in.placement(), config);
                case OUT_OF_SERVICE_TAG -> tag;
                // Tagged "do not use": the damage check was skipped on purpose (no request to the
                // visual model). What it did deliver is still evaluated.
                default -> outOfService && !byItem.containsKey(item)
                        ? ItemResult.notChecked(item, TagRules.SKIPPED)
                        : personOnly(item, byItem, ApplicabilityRules.of(item, profile))
                        ? ItemResult.notChecked(item, PERSON_ONLY)
                        : ItemEvaluator.evaluate(item, byItem.getOrDefault(item, List.of()),
                        ApplicabilityRules.of(item, profile), config);
            };
            items.add(r);
        }

        Decision.Outcome outcome = Decision.decide(items, issues, outOfService, config.stufe());
        return new LadderResult(
                ladderId,
                in.sourceFile(),
                in.inspectedAt(),
                reference,
                profile,
                in.label(),
                LabelRules.nextInspectionText(in.label(), config),
                in.overviewPhoto(),
                items,
                outcome.verdict(),
                outcome.reasons(),
                outcome.openItems(),
                outcome.issues(),
                in.label() != null && config.confident(in.label().masterConfidence()),
                outOfService);
    }

    /** Remark of items left to a person; Decision keeps them off the check list. */
    public static final String PERSON_ONLY = "durch befähigte Person zu prüfen (per Kamera nicht prüfbar)";

    /** A function/lubrication item without any finding that may apply to this ladder. */
    private static boolean personOnly(CheckItem item, Map<CheckItem, List<Observation>> byItem,
                                      quadcon.protocol.model.Applicability applicability) {
        return item.personOnly() && !byItem.containsKey(item)
                && applicability != quadcon.protocol.model.Applicability.NOT_APPLICABLE;
    }

    /** Later of run date and inspection date: a later reference can only find more overdue labels. */
    private LocalDate referenceDate(LadderInput in) {
        LocalDate today = config.today();
        if (in.inspectedAt() == null) {
            return today;
        }
        LocalDate inspected = in.inspectedAt().toLocalDate();
        return inspected.isAfter(today) ? inspected : today;
    }
}
