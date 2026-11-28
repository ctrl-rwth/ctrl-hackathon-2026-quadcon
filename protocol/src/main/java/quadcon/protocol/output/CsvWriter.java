package quadcon.protocol.output;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.List;
import quadcon.protocol.rules.Fmt;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * CSV: semicolon, UTF-8 with BOM (Excel), CRLF, decimal comma.
 * One row per ladder and check item, one row per general issue, one result row (K8) per ladder.
 * The verdict is repeated in every row so the sheet can be filtered by it.
 */
public final class CsvWriter {

    public static final List<String> HEADER = List.of(
            "ladder_id", "inspected_at", "ladder_type", "material", "manufacturer", "article_number",
            "next_inspection", "item_no", "section", "item", "phase", "status", "confidence",
            "remark", "photo", "verdict");

    private static final String SEP = ";";
    private static final String EOL = "\r\n";
    private static final String BOM = "﻿";

    public void write(List<LadderResult> results, Path out) throws IOException {
        Path dir = out.toAbsolutePath().getParent();
        Files.createDirectories(dir);
        Path tmp = Files.createTempFile(dir, ".protocol-", ".csv.tmp");
        try {
            Files.writeString(tmp, toCsv(results), StandardCharsets.UTF_8);
            try {
                Files.move(tmp, out, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, out, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }

    public String toCsv(List<LadderResult> results) {
        StringBuilder sb = new StringBuilder(BOM);
        line(sb, HEADER);
        for (LadderResult r : results) {
            for (ItemResult i : r.items()) {
                line(sb, row(r, i.item().number(), i.item().section().label(), i.item().label(),
                        String.valueOf(i.item().phase().number()), i.status().name(),
                        Fmt.conf(i.confidence()), i.remark(), i.photo() == null ? "" : i.photo().toString()));
            }
            for (String issue : r.issues()) {
                line(sb, row(r, "ALLG", "Allgemein", "Eingabe/Identifikation", "", "NOT_CHECKED", "", issue, ""));
            }
            line(sb, row(r, "K8", "Kontrollergebnis", Texts.verdict(r.verdict()), "", "", "",
                    summary(r), r.overviewPhoto() == null ? "" : r.overviewPhoto().toString()));
        }
        return sb.toString();
    }

    private static List<String> row(LadderResult r, String no, String section, String item, String phase,
                                    String status, String conf, String remark, String photo) {
        List<String> cells = new ArrayList<>();
        cells.add(r.ladderId());
        cells.add(r.inspectedAt() == null ? "" : r.inspectedAt().toString());
        cells.add(Texts.german(r.profile().type()));
        cells.add(Texts.german(r.profile().material()));
        cells.add(r.label() == null || r.label().manufacturer() == null ? "" : r.label().manufacturer());
        cells.add(r.label() == null || r.label().articleNumber() == null ? "" : r.label().articleNumber());
        cells.add(r.nextInspection() == null ? "" : r.nextInspection());
        cells.add(no);
        cells.add(section);
        cells.add(item);
        cells.add(phase);
        cells.add(status);
        cells.add(conf);
        cells.add(remark == null ? "" : remark);
        cells.add(photo);
        cells.add(r.verdict().name());
        return cells;
    }

    private static String summary(LadderResult r) {
        List<String> f = Texts.findings(r);
        return f.isEmpty() ? "kein Mangel erkannt. " + Texts.DISCLAIMER : String.join(" | ", f);
    }

    private static void line(StringBuilder sb, List<String> cells) {
        for (int i = 0; i < cells.size(); i++) {
            if (i > 0) {
                sb.append(SEP);
            }
            sb.append(cell(cells.get(i)));
        }
        sb.append(EOL);
    }

    /**
     * Escapes one cell. Cells starting with = + - @ or a tab/CR are prefixed with ' so Excel does not
     * execute them as formulas (CSV injection); text comes partly from the VLM.
     */
    static String cell(String value) {
        if (value == null || value.isEmpty()) {
            return "";
        }
        String v = value;
        char first = v.charAt(0);
        if (first == '=' || first == '+' || first == '-' || first == '@' || first == '\t' || first == '\r') {
            v = "'" + v;
        }
        if (v.contains(SEP) || v.contains("\"") || v.contains("\n") || v.contains("\r")) {
            v = "\"" + v.replace("\"", "\"\"") + "\"";
        }
        return v;
    }
}
