package quadcon.protocol.rules;

import java.nio.file.Path;
import java.util.Objects;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

/**
 * Final result of one check item. confidence, remark and photo may be null.
 * suspected: NOT_CHECKED, but something points to a defect (a defect below the confidence
 * threshold, a possible "do not use" tag, an angle at a limit, a possible pallet). In both
 * levels (Stufe) such an item keeps the ladder from OK; a plain "could not see" does so only in STRENG.
 */
public record ItemResult(CheckItem item, Status status, Double confidence, String remark, Path photo, boolean suspected) {

    public ItemResult {
        Objects.requireNonNull(item, "item");
        Objects.requireNonNull(status, "status");
    }

    public ItemResult(CheckItem item, Status status, Double confidence, String remark, Path photo) {
        this(item, status, confidence, remark, photo, false);
    }

    /** NOT_CHECKED with a hint of a defect. */
    static ItemResult suspect(CheckItem item, Double confidence, String remark, Path photo) {
        return new ItemResult(item, Status.NOT_CHECKED, confidence, remark, photo, true);
    }

    static ItemResult notChecked(CheckItem item, String remark) {
        return new ItemResult(item, Status.NOT_CHECKED, null, remark, null);
    }

    static ItemResult notApplicable(CheckItem item, String remark) {
        return new ItemResult(item, Status.NOT_APPLICABLE, null, remark, null);
    }
}
