package quadcon.protocol.output;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.List;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * {@code results.json}: the verdict of every ladder in machine-readable form, for other programs
 * (the Python patrol reads it back into its records). Same content as the CSV, no new decision.
 */
public final class ResultsWriter {

    /** @param pdfs PDF per ladder in the order of {@code results}; entries may be null */
    public void write(List<LadderResult> results, List<Path> pdfs, Path file) throws IOException {
        JsonArray ladders = new JsonArray();
        for (int i = 0; i < results.size(); i++) {
            LadderResult r = results.get(i);
            JsonObject o = new JsonObject();
            o.addProperty("input_file", r.sourceFile().getFileName().toString());
            o.addProperty("ladder_id", r.ladderId());
            o.addProperty("verdict", r.verdict().name());
            o.addProperty("verdict_text", Texts.verdict(r));
            o.add("hints", lines(r.hints()));
            o.addProperty("out_of_service", r.outOfService());
            o.addProperty("next_inspection", r.nextInspection());
            o.add("reasons", lines(r.reasons()));
            o.add("open_items", lines(r.openItems()));
            JsonArray issues = new JsonArray();
            r.issues().forEach(issues::add);
            o.add("issues", issues);
            Path pdf = i < pdfs.size() ? pdfs.get(i) : null;
            o.addProperty("pdf", pdf == null ? null : pdf.toAbsolutePath().toString());
            ladders.add(o);
        }
        JsonObject root = new JsonObject();
        root.addProperty("disclaimer", Texts.DISCLAIMER);
        root.add("ladders", ladders);
        String json = new GsonBuilder().setPrettyPrinting().serializeNulls().disableHtmlEscaping().create().toJson(root);
        Path abs = file.toAbsolutePath();
        Files.createDirectories(abs.getParent());
        Path tmp = Files.createTempFile(abs.getParent(), ".results-", ".json.tmp");
        try {
            Files.writeString(tmp, json + "\n", StandardCharsets.UTF_8);
            try {
                Files.move(tmp, abs, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, abs, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }

    private static JsonArray lines(List<ItemResult> items) {
        JsonArray a = new JsonArray();
        for (ItemResult i : items) {
            JsonObject o = new JsonObject();
            o.addProperty("item", i.item().name());
            o.addProperty("number", i.item().number());
            o.addProperty("status", i.status().name());
            o.addProperty("text", Texts.describe(i));
            a.add(o);
        }
        return a;
    }
}
