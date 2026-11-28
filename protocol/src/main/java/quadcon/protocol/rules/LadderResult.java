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
        boolean labelDataTrusted) {

    public LadderResult {
        items = List.copyOf(items);
        reasons = List.copyOf(reasons);
        openItems = List.copyOf(openItems);
        issues = List.copyOf(issues);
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
