package quadcon.protocol.rules;

import java.nio.file.Path;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.model.LadderProfile;
import quadcon.protocol.model.Verdict;

/**
 * Complete result for one ladder: everything CSV, PDF and Telegram need.
 * labelDataTrusted: the label's master data (steps, length, manufacturer, article number) were read
 * with enough confidence to be printed on the form.
 * outOfService: the ladder carries a "do not use" tag (item A1); its damage check was skipped.
 */
public record LadderResult(
        String ladderId,
        Path sourceFile,
        OffsetDateTime inspectedAt,
        LocalDate referenceDate,
        LadderProfile profile,
        LabelData label,
        String nextInspection,
        Path overviewPhoto,
        List<ItemResult> items,
        Verdict verdict,
        List<ItemResult> reasons,
        List<ItemResult> openItems,
        List<String> issues,
        boolean labelDataTrusted,
        boolean outOfService) {

    public LadderResult {
        items = List.copyOf(items);
        reasons = List.copyOf(reasons);
        openItems = List.copyOf(openItems);
        issues = List.copyOf(issues);
    }

    public LadderResult(String ladderId, Path sourceFile, OffsetDateTime inspectedAt, LocalDate referenceDate,
                        LadderProfile profile, LabelData label, String nextInspection, Path overviewPhoto,
                        List<ItemResult> items, Verdict verdict, List<ItemResult> reasons,
                        List<ItemResult> openItems, List<String> issues, boolean labelDataTrusted) {
        this(ladderId, sourceFile, inspectedAt, referenceDate, profile, label, nextInspection, overviewPhoto,
                items, verdict, reasons, openItems, issues, labelDataTrusted, false);
    }

    /**
     * Stufe PRAXIS: items that could not be seen (or soft defects) but are no reason against OK.
     * Empty in STRENG, where all of them are on the check list.
     */
    public List<ItemResult> hints() {
        java.util.Set<ItemResult> listed = new java.util.HashSet<>(reasons);
        listed.addAll(openItems);
        return items.stream()
                .filter(i -> i.status() == quadcon.protocol.model.Status.DEFECT
                        || i.status() == quadcon.protocol.model.Status.NOT_CHECKED)
                .filter(i -> !listed.contains(i) && !Decision.leftToPerson(i))
                .filter(i -> !outOfService)
                .toList();
    }

    /** Items left to a competent person (function, lubrication): shown, but not a reason against OK. */
    public List<ItemResult> personItems() {
        return items.stream().filter(Decision::leftToPerson).toList();
    }

    /** The A1 result (tag), or null. */
    public ItemResult tag() {
        return items.stream().filter(i -> i.item() == quadcon.protocol.model.CheckItem.OUT_OF_SERVICE_TAG)
                .findFirst().orElse(null);
    }

    /** Photos worth sending: overview first, then photos of defects and open items. */
    public List<Path> evidencePhotos() {
        java.util.LinkedHashSet<Path> photos = new java.util.LinkedHashSet<>();
        if (overviewPhoto != null) {
            photos.add(overviewPhoto);
        }
        for (ItemResult r : reasons) {
            if (r.photo() != null) {
                photos.add(r.photo());
            }
        }
        for (ItemResult r : openItems) {
            if (r.photo() != null) {
                photos.add(r.photo());
            }
        }
        return List.copyOf(photos);
    }
}
