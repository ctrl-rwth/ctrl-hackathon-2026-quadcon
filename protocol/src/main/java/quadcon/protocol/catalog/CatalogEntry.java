package quadcon.protocol.catalog;

import java.util.List;
import java.util.Locale;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/**
 * One ladder model (article number) of a manufacturer. Every field may be null (not known).
 *
 * @param treads  steps/rungs per ladder part, as printed on the type label ("2 x 10" -> 10)
 * @param parts   number of ladder parts ("2 x 10" -> 2), 1 for a single leaning ladder
 * @param lengths all known lengths in metres (manufacturers changed some lengths over the years)
 * @param status  VERIFIED = from manufacturer catalogs; LEARNED = read from a label photo, not checked by a person
 * @param sources where the data comes from (catalog ids, photo paths)
 */
public record CatalogEntry(
        String manufacturer,
        String articleNumber,
        String model,
        LadderType type,
        TreadType tread,
        Material material,
        Integer treads,
        Integer parts,
        List<Double> lengths,
        List<String> eans,
        Status status,
        List<String> sources) {

    /** Where an entry comes from. Only VERIFIED entries may confirm or fill label fields. */
    public enum Status { VERIFIED, LEARNED }

    public CatalogEntry {
        lengths = lengths == null ? List.of() : List.copyOf(lengths);
        eans = eans == null ? List.of() : List.copyOf(eans);
        sources = sources == null ? List.of() : List.copyOf(sources);
    }

    /** Article numbers compared without spaces and case. */
    public static String normalizeArticle(String article) {
        return article == null ? null : article.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
    }

    /** The one length if exactly one is known, else null (several catalog revisions: do not pick one). */
    public Double singleLength() {
        return lengths.size() == 1 ? lengths.get(0) : null;
    }

    /** Readable short description for logs and remarks. */
    public String describe() {
        return manufacturer + " " + articleNumber + (model == null ? "" : " (" + model + ")");
    }
}
