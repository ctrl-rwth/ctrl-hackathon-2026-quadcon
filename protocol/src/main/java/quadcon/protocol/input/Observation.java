package quadcon.protocol.input;

import java.nio.file.Path;
import quadcon.protocol.model.CheckItem;

/**
 * One entry of the "items" list. finding/confidence are null if missing or invalid.
 * photo is null if missing or the file does not exist.
 */
public record Observation(CheckItem item, Finding finding, Double confidence, String remark, Path photo) {
}
