package quadcon.protocol.rules;

import java.nio.file.Path;
import java.util.Objects;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

/** Final result of one check item. confidence, remark and photo may be null. */
public record ItemResult(CheckItem item, Status status, Double confidence, String remark, Path photo) {

    public ItemResult {
        Objects.requireNonNull(item, "item");
        Objects.requireNonNull(status, "status");
    }

    static ItemResult notChecked(CheckItem item, String remark) {
        return new ItemResult(item, Status.NOT_CHECKED, null, remark, null);
    }

    static ItemResult notApplicable(CheckItem item, String remark) {
        return new ItemResult(item, Status.NOT_APPLICABLE, null, remark, null);
    }
}
