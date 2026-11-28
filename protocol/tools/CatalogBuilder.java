import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.text.PDFTextStripper;

/**
 * Builds the verified ladder catalog (src/main/resources/catalog/ladders.json) from public
 * manufacturer price lists and catalogs (PDF). One-off developer tool, not part of the jar.
 *
 * <pre>
 * gradle -p protocol jar
 * java -cp protocol/build/libs/ladder-protocol.jar protocol/tools/CatalogBuilder.java \
 *      protocol/build/catalog-cache protocol/src/main/resources/catalog/ladders.json
 * </pre>
 *
 * Every value comes from a table row of a catalog; nothing is guessed. If two catalogs give
 * different values for the same article number, the field is left empty (listed in "conflicts").
 * Material is only set when the product name says it ("Alu-", "Holz-", ...).
 */
public class CatalogBuilder {

    record Source(String id, String manufacturer, String title, String url) {
    }

    /** Newest first. Only public documents that are linked from search results. */
    static final List<Source> SOURCES = List.of(
            new Source("layher-2026-betriebshof", "Layher",
                    "Layher Steigtechnik, Produkte für den Betriebshof, April 2026 (Art.-Nr. 8118.108)",
                    "https://shopmtn.de/cdn/shop/files/DE-LAYHERINFO-PRODUKTE-BETRIEBSHOF-ST-8118108.pdf"),
            new Source("layher-industrie", "Layher",
                    "Layher Steigtechnik, Preisliste Steigtechnik Industrie",
                    "https://shopmtn.de/cdn/shop/files/DE-PREISLISTE-STEIGTECHNIK-INDUSTRIE.pdf"),
            new Source("layher-2024-25", "Layher",
                    "Layher Steigtechnik, Katalog/Preisliste 2024-25",
                    "https://www.leiternprofi24.de/media/86/5a/32/1711524714/Steigtechnik%2024-25.pdf"),
            new Source("layher-2023-24", "Layher",
                    "Layher Steigtechnik, Preisliste 2023-24",
                    "https://www.leiternprofi24.de/media/da/f9/58/1683801065/DE_Steigtechnik_Preisliste%2023-24.pdf"),
            new Source("layher-2022", "Layher",
                    "Layher Steigtechnik, Preisliste ab 01.04.2022",
                    "https://www.vonguttenberg.de/wp-content/uploads/2023/03/Layher-Steigtechnik-Preisliste-ab-01.04.2022.pdf"),
            new Source("layher-gesamt", "Layher",
                    "Layher Steigtechnik, Gesamtkatalog (ältere Ausgabe)",
                    "https://leiternprofi24.de/media/07/80/23/1668599825/Layher%20Gesamtkatalog.pdf"),
            new Source("euroline-2025-26", "euroline",
                    "euroline, Gesamtkatalog 2025-2026",
                    "https://leiternprofi24.de/media/9f/28/13/1736438514/Gesamtkatalog%202025-2026.pdf"),
            new Source("euroline-2023-24", "euroline",
                    "euroline, Gesamtkatalog 2023-2024",
                    "https://leiternprofi24.de/media/a6/bd/c1/1670916308/Euroline%20Gesamtkatalog%202023-2024%20mit%20Preise%20E-mail.pdf"),
            new Source("euroline-alt", "euroline",
                    "euroline, Gesamtkatalog (ältere Ausgabe)",
                    "https://leiternprofi24.de/media/fc/55/05/1645694878/Euroline_gesamtkatalog.pdf"));

    /** EANs read from the nesseler photos (decoded or check digit verified), linked to the article on the same label. */
    static final List<String[]> PHOTO_EANS = List.of(
            new String[] {"Layher", "1043.010", "4035209906149", "Foto ladder_01 (EAN unter dem Typenschild, Prüfziffer korrekt)"},
            new String[] {"Layher", "1042.018", "4035209386477", "Foto ladder_10 (EAN unter dem Typenschild, Prüfziffer korrekt)"},
            new String[] {"euroline", "3257708", "4003311325080", "Fotos ladder_05/ladder_13 (Barcode mit ZXing dekodiert)"});

    /** GS1 company prefixes seen on the labels: the first 7 digits of the EAN name the manufacturer. */
    static final Map<String, String> GS1_PREFIXES = Map.of("4035209", "Layher", "4003311", "euroline");

    /** One catalog row. */
    static final class Row {
        String manufacturer;
        String article;
        String model;
        String type;
        String tread;
        String material;
        Integer treads;
        Integer parts;
        String treadsText;
        Double length;
        String source;
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 2) {
            System.err.println("Aufruf: CatalogBuilder CACHE_DIR OUTPUT_JSON");
            System.exit(1);
        }
        Path cache = Path.of(args[0]);
        Path output = Path.of(args[1]);
        Files.createDirectories(cache);
        HttpClient http = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NORMAL)
                .connectTimeout(Duration.ofSeconds(30)).build();

        List<Row> rows = new ArrayList<>();
        Map<Source, List<String>> texts = new LinkedHashMap<>();
        for (Source s : SOURCES) {
            Path pdf = cache.resolve(s.id() + ".pdf");
            if (!Files.isRegularFile(pdf) || Files.size(pdf) < 10_000) {
                System.out.println("lade " + s.url());
                HttpRequest req = HttpRequest.newBuilder(URI.create(s.url()))
                        .header("User-Agent", "Mozilla/5.0 (ladder-protocol catalog builder)")
                        .timeout(Duration.ofMinutes(5)).GET().build();
                HttpResponse<byte[]> resp = http.send(req, HttpResponse.BodyHandlers.ofByteArray());
                byte[] body = resp.body();
                if (resp.statusCode() != 200 || body.length < 5 || !new String(body, 0, 5, StandardCharsets.US_ASCII).equals("%PDF-")) {
                    System.err.println("  übersprungen: kein PDF (HTTP " + resp.statusCode() + ")");
                    continue;
                }
                Files.write(pdf, body);
            }
            texts.put(s, text(pdf));
        }
        // Layher series names do not change between years ("TOPIC 1042" = Stufenanlegeleiter), but
        // older two-column catalogs print the name apart from the number: collect them from all catalogs.
        Map<String, String> layherHeadings = new LinkedHashMap<>();
        texts.forEach((s, lines) -> {
            if (s.manufacturer().equals("Layher")) {
                layherHeadings(lines, layherHeadings);
            }
        });
        for (var e : texts.entrySet()) {
            Source s = e.getKey();
            List<Row> found = s.manufacturer().equals("Layher")
                    ? parseLayher(e.getValue(), layherHeadings, s.id())
                    : parseEuroline(e.getValue(), s.id());
            System.out.printf("%-24s %4d Zeilen%n", s.id(), found.size());
            rows.addAll(found);
        }

        JsonObject root = merge(rows);
        String json = new GsonBuilder().setPrettyPrinting().serializeNulls().disableHtmlEscaping().create().toJson(root);
        Files.createDirectories(output.toAbsolutePath().getParent());
        Files.writeString(output, json + "\n", StandardCharsets.UTF_8);
        System.out.println(root.getAsJsonArray("ladders").size() + " Leitern -> " + output);
    }

    static List<String> text(Path pdf) throws IOException {
        try (var doc = Loader.loadPDF(pdf.toFile())) {
            PDFTextStripper stripper = new PDFTextStripper();
            stripper.setSortByPosition(true);
            List<String> out = new ArrayList<>();
            for (String l : stripper.getText(doc).split("\\R")) {
                out.add(l.replace('\t', ' ').replace(' ', ' ').replaceAll(" {2,}", " ").strip());
            }
            return out;
        }
    }

    // ---------------------------------------------------------------- Layher

    /** "Stufenanlegeleiter TOPIC 1042", "Stufenstehleiter einseitig begehbar TOPIC 1064", "Maschinentritt 1075". */
    static final Pattern LAYHER_HEADING = Pattern.compile(
            "((?:Alu-)?[A-ZÄÖÜ][\\wäöüß-]*(?:leiter|tritt|treppe)(?: (?:einseitig|beidseitig) begehbar)?) (?:TOPIC )?(\\d{4}(?:\\.\\d)?)\\b");

    /**
     * Table row: length, number of treads ("2 x 10" or "18"), 1-5 more numeric columns, article number.
     * Not anchored: the PDF text layout sometimes puts two rows or a footnote on one line.
     */
    static final Pattern LAYHER_ROW = Pattern.compile(
            // a row starts at the line start, after text, or right after "article [flags] price" of a previous row
            "(?:^|(?<=[A-Za-zÄÖÜäöüß)\\-][.:;]? )|(?<=\\d{4}\\.\\d{3} \\d{1,4},\\d{2} )|(?<=\\d{4}\\.\\d{3} [A-Z] \\d{1,4},\\d{2} )"
                    + "|(?<=\\d{4}\\.\\d{3} [A-Z] [A-Z] \\d{1,4},\\d{2} ))"
                    + "(\\d{1,2},\\d{2}) (\\d{1,2}(?: ?x ?\\d{1,2})?) (?:\\d{1,4}(?:,\\d{1,2})? ){1,5}(\\d{4}\\.\\d{3})\\b");

    /** Series number -> product name; the first (newest) catalog wins. */
    static void layherHeadings(List<String> lines, Map<String, String> headings) {
        for (String l : lines) {
            Matcher m = LAYHER_HEADING.matcher(l);
            while (m.find()) {
                headings.putIfAbsent(m.group(2), m.group(1));
            }
        }
    }

    static List<Row> parseLayher(List<String> lines, Map<String, String> headings, String source) {
        List<Row> rows = new ArrayList<>();
        for (String l : lines) {
            Matcher m = LAYHER_ROW.matcher(l);
            while (m.find()) {
                Row r = layherRow(m, headings, source);
                if (r != null) {
                    rows.add(r);
                }
            }
        }
        return rows;
    }

    /** @return null if no product heading belongs to the article (accessory, spare part) */
    static Row layherRow(Matcher m, Map<String, String> headings, String source) {
        String article = m.group(3);
        // longest heading prefix: "1043.1" for 1043.113, "1043" for 1043.010
        String model = null;
        String series = null;
        for (var h : headings.entrySet()) {
            String key = h.getKey();
            boolean match = key.contains(".") ? article.startsWith(key) : article.startsWith(key + ".");
            if (match && (series == null || key.length() > series.length())) {
                series = key;
                model = h.getValue();
            }
        }
        if (model == null || type(model) == null) {
            return null;
        }
        Row r = new Row();
        r.manufacturer = "Layher";
        r.article = article;
        r.model = model + " " + (series.length() == 4 ? "TOPIC " + series : series);
        r.type = type(model);
        r.tread = tread(model);
        r.material = material(model);
        treads(r, m.group(2));
        r.length = number(m.group(1));
        r.source = source;
        return plausible(r) ? r : null;
    }

    /** Rejects rows where the text layout mixed up columns. */
    static boolean plausible(Row r) {
        return r.treads >= 1 && r.treads <= 40 && r.parts >= 1 && r.parts <= 4
                && (r.length == null || (r.length >= 0.2 && r.length <= 15.0));
    }

    // ---------------------------------------------------------------- euroline

    /** "Nr. 30174 | Alu-Stufenanlegeleiter" (new) or "Nr. 307 Alu-Mehrzweckleiter 3-teilig" (old). */
    static final Pattern EUROLINE_HEADING = Pattern.compile("^Nr\\. (\\d{3,7})(?: *\\| *| )(.+)$");
    static final Pattern EUROLINE_ARTICLES = Pattern.compile("^(?:Artikelnummer|Artikelnr\\.) ((?:\\d{7} ?)+)$");

    static List<Row> parseEuroline(List<String> lines, String source) {
        List<Row> rows = new ArrayList<>();
        for (int i = 0; i < lines.size(); i++) {
            Matcher a = EUROLINE_ARTICLES.matcher(lines.get(i));
            if (!a.matches()) {
                continue;
            }
            String[] articles = a.group(1).strip().split(" ");
            String[] counts = null;
            String countLabel = null;
            String[] lengths = null;
            for (int j = i + 1; j < Math.min(lines.size(), i + 8); j++) {
                String l = lines.get(j);
                if (EUROLINE_ARTICLES.matcher(l).matches()) {
                    break;
                }
                Matcher c = Pattern.compile("^(Stufenanzahl|Sprossenanzahl) (.+)$").matcher(l);
                if (c.matches() && counts == null) {
                    countLabel = c.group(1);
                    counts = cells(c.group(2), "\\d{1,2}(?: ?x ?\\d{1,2})?");
                }
                Matcher len = Pattern.compile("^(?:Leiterlänge|Länge) \\(m\\) (.+)$").matcher(l);
                if (len.matches() && lengths == null) {
                    lengths = cells(len.group(1), "\\d{1,2},\\d{2}");
                }
            }
            if (counts == null || counts.length != articles.length) {
                continue; // accessory, spare part or a table the text layout broke apart
            }
            if (lengths != null && lengths.length != articles.length) {
                lengths = null;
            }
            // Product heading: nearest one above whose number is the longest prefix of the FIRST
            // article of the table (a table belongs to one product; larger sizes may have another
            // prefix, e.g. Nr. 30177: 3017706 ... 3017818).
            String model = null;
            int bestLen = 0;
            for (int j = i - 1; j >= Math.max(0, i - 150); j--) {
                Matcher h = EUROLINE_HEADING.matcher(lines.get(j));
                if (h.matches() && articles[0].startsWith(h.group(1)) && h.group(1).length() > bestLen) {
                    bestLen = h.group(1).length();
                    model = "Nr. " + h.group(1) + " " + h.group(2).replaceAll("\\s*\\|.*$", "").strip();
                }
            }
            String tableTread = countLabel.startsWith("Stufen") ? "STEPS" : "RUNGS";
            String nameTread = model == null ? null : tread(model);
            for (int k = 0; k < articles.length; k++) {
                Row r = new Row();
                r.manufacturer = "euroline";
                r.article = articles[k];
                r.model = model;
                r.type = model == null ? null : type(model);
                // table header and product name must agree ("Sprossenstehleiter" with "Stufenanzahl" -> unknown)
                r.tread = nameTread == null || nameTread.equals(tableTread) ? tableTread : null;
                r.material = model == null ? null : material(model);
                treads(r, counts[k]);
                r.length = lengths == null ? null : number(lengths[k]);
                r.source = source;
                if (plausible(r)) {
                    rows.add(r);
                }
            }
        }
        return rows;
    }

    /** Splits a table row into cells of the given pattern; null if anything else is in between. */
    static String[] cells(String row, String cell) {
        Matcher m = Pattern.compile("^(?:(" + cell + ")(?: |$))+$").matcher(row.strip() + " ");
        if (!m.matches()) {
            return null;
        }
        List<String> out = new ArrayList<>();
        Matcher each = Pattern.compile(cell).matcher(row);
        while (each.find()) {
            out.add(each.group());
        }
        return out.toArray(String[]::new);
    }

    // ---------------------------------------------------------------- mapping

    static String type(String name) {
        String n = compact(name);
        if (n.contains("seilzug")) {
            return "ROPE_LADDER";
        }
        if (n.contains("schiebeleiter")) {
            return "EXTENSION_LADDER";
        }
        if (n.contains("mehrzweck") || n.contains("allzweck")) {
            return "MULTIPURPOSE_LADDER";
        }
        if (n.contains("podestleiter") || n.contains("plattformleiter")) {
            return "PLATFORM_LADDER";
        }
        if (n.contains("steckleiter")) {
            return "SECTION_LADDER";
        }
        if (n.contains("stehleiter") || n.contains("haushaltsleiter")) {
            return "STEPLADDER";
        }
        if (n.contains("anlegeleiter")) {
            return "LEANING_LADDER";
        }
        if (n.contains("tritt")) {
            return "STEP_STOOL";
        }
        if (n.contains("leiter") || n.contains("treppe")) {
            return "OTHER";
        }
        return null;
    }

    static String tread(String name) {
        String n = compact(name);
        if (n.contains("sprossen")) {
            return "RUNGS";
        }
        if (n.contains("stufen")) {
            return "STEPS";
        }
        return null;
    }

    static String material(String name) {
        String n = compact(name);
        boolean alu = n.startsWith("alu") || n.contains("alu-") || n.contains("aluminium");
        boolean wood = n.startsWith("holz") || n.contains("holz-") || n.contains("-holz");
        if (n.contains("holz/alu") || (alu && wood)) {
            return null;
        }
        if (alu) {
            return "ALUMINIUM";
        }
        if (wood) {
            return "WOOD";
        }
        return null;
    }

    static void treads(Row r, String text) {
        String t = text.replaceAll("\\s+", "");
        r.treadsText = text.replaceAll("\\s*x\\s*", " x ");
        if (t.contains("x")) {
            String[] p = t.split("x");
            r.parts = Integer.parseInt(p[0]);
            r.treads = Integer.parseInt(p[1]);
        } else {
            r.parts = 1;
            r.treads = Integer.parseInt(t);
        }
    }

    static Double number(String s) {
        return s == null ? null : Double.parseDouble(s.replace(',', '.'));
    }

    // ---------------------------------------------------------------- merge

    static JsonObject merge(List<Row> rows) {
        Map<String, List<Row>> byArticle = new TreeMap<>();
        for (Row r : rows) {
            byArticle.computeIfAbsent(r.manufacturer + "|" + r.article, k -> new ArrayList<>()).add(r);
        }
        JsonArray ladders = new JsonArray();
        for (var e : byArticle.entrySet()) {
            List<Row> list = e.getValue(); // newest source first (sources are processed in that order)
            Row first = list.get(0);
            JsonObject o = new JsonObject();
            List<String> conflicts = new ArrayList<>();
            o.addProperty("manufacturer", first.manufacturer);
            o.addProperty("article_number", first.article);
            o.addProperty("model", firstNonNull(list, r -> r.model));
            o.addProperty("ladder_type", (String) agreed(list, r -> r.type, "ladder_type", conflicts));
            o.addProperty("tread_type", (String) agreed(list, r -> r.tread, "tread_type", conflicts));
            o.addProperty("material", (String) agreed(list, r -> r.material, "material", conflicts));
            Integer treads = agreed(list, r -> r.treads, "treads", conflicts);
            Integer parts = agreed(list, r -> r.parts, "parts", conflicts);
            o.addProperty("treads", treads);
            o.addProperty("parts", parts);
            o.addProperty("treads_text", treads == null || parts == null ? null : first.treadsText);
            o.add("length_m", lengths(list, conflicts));
            JsonArray eans = new JsonArray();
            JsonArray eanSources = new JsonArray();
            for (String[] p : PHOTO_EANS) {
                if (p[0].equals(first.manufacturer) && p[1].equals(first.article)) {
                    eans.add(p[2]);
                    eanSources.add(p[3]);
                }
            }
            o.add("ean", eans);
            JsonArray src = new JsonArray();
            list.stream().map(r -> r.source).distinct().forEach(src::add);
            eanSources.forEach(src::add);
            o.add("sources", src);
            JsonArray c = new JsonArray();
            conflicts.forEach(c::add);
            o.add("conflicts", c);
            ladders.add(o);
        }
        for (String[] p : PHOTO_EANS) {
            if (!byArticle.containsKey(p[0] + "|" + p[1])) {
                throw new IllegalStateException("EAN ohne Katalogeintrag: " + p[1]);
            }
        }

        JsonObject root = new JsonObject();
        JsonArray comment = new JsonArray();
        comment.add("Verified ladder catalog, generated by protocol/tools/CatalogBuilder.java. Do not edit by hand.");
        comment.add("Every value comes from a table row of a manufacturer price list/catalog (see sources).");
        comment.add("treads = steps/rungs per part as printed on the type label; parts = number of ladder parts (2 x 10 -> parts 2, treads 10).");
        comment.add("length_m = all lengths printed for this article number (Layher changed some lengths between catalog years; the label shows one of them).");
        comment.add("null / [] = not in the catalog or contradicting values in different catalogs (see conflicts).");
        root.add("_comment", comment);
        root.addProperty("generated", LocalDate.now().toString());
        JsonArray sources = new JsonArray();
        for (Source s : SOURCES) {
            JsonObject so = new JsonObject();
            so.addProperty("id", s.id());
            so.addProperty("title", s.title());
            so.addProperty("url", s.url());
            sources.add(so);
        }
        root.add("sources", sources);
        JsonObject gs1 = new JsonObject();
        new TreeMap<>(GS1_PREFIXES).forEach(gs1::addProperty);
        root.add("gs1_prefixes", gs1);
        root.add("ladders", ladders);
        return root;
    }

    interface Getter<T> {
        T get(Row r);
    }

    static String firstNonNull(List<Row> list, Getter<String> g) {
        return list.stream().map(g::get).filter(Objects::nonNull).findFirst().orElse(null);
    }

    /** The value all catalogs agree on (ignoring catalogs without it); null and a conflict note otherwise. */
    static <T> T agreed(List<Row> list, Getter<T> g, String field, List<String> conflicts) {
        List<T> values = list.stream().map(g::get).filter(Objects::nonNull).distinct().toList();
        if (values.size() > 1) {
            conflicts.add(field + ": " + values);
            return null;
        }
        return values.isEmpty() ? null : values.get(0);
    }

    /**
     * All lengths of the article in the catalogs (newest first). Model revisions differ by a few
     * centimetres up to about 0.3 m; a larger spread means two different columns were read
     * (e.g. length and height of a step stool): then no length at all.
     */
    static JsonArray lengths(List<Row> list, List<String> conflicts) {
        List<Double> values = list.stream().map(r -> r.length).filter(Objects::nonNull).distinct().toList();
        JsonArray out = new JsonArray();
        if (values.isEmpty()) {
            return out;
        }
        double min = values.stream().mapToDouble(Double::doubleValue).min().orElseThrow();
        double max = values.stream().mapToDouble(Double::doubleValue).max().orElseThrow();
        if (max - min > 0.6) {
            conflicts.add("length_m: " + values);
            return out;
        }
        values.forEach(out::add);
        return out;
    }

    /** Lower case, without spaces and without the leading "Nr. 30174" (PDF text splits words: "Stufena nlegeleiter"). */
    static String compact(String name) {
        return name.toLowerCase(Locale.ROOT).replaceFirst("^nr\\. ?\\d+ ?", "").replaceAll("\\s+", "");
    }
}
