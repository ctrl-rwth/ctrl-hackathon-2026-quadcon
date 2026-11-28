package quadcon.protocol.input;

import java.nio.file.Path;

/**
 * The "out_of_service_tag" block: what the "do not use" tag detector saw on the ladder.
 *
 * @param confidence highest score of a tag box on the ladder's photos, 0 if no box at all;
 *                   null if missing or invalid
 * @param photo      the photo that score came from (with the box drawn), may be null
 */
public record TagData(Double confidence, Path photo) {
}
