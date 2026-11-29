package quadcon.protocol.label;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.zxing.BarcodeFormat;
import com.google.zxing.common.BitMatrix;
import com.google.zxing.oned.Code128Writer;
import com.google.zxing.oned.EAN13Writer;
import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.Deque;
import javax.imageio.ImageIO;

/** Test helpers: synthetic label images with real barcodes, and fake VLM responses. */
final class LabelTestData {

    private LabelTestData() {
    }

    /** White image with a Code128 serial barcode and an EAN-13, like a Layher label. */
    static BufferedImage labelImage(String serial, String ean) {
        BufferedImage img = new BufferedImage(900, 700, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = img.createGraphics();
        g.setColor(Color.WHITE);
        g.fillRect(0, 0, 900, 700);
        if (serial != null) {
            draw(img, new Code128Writer().encode(serial, BarcodeFormat.CODE_128, 500, 120), 100, 80);
        }
        if (ean != null) {
            draw(img, new EAN13Writer().encode(ean, BarcodeFormat.EAN_13, 500, 120), 100, 400);
        }
        g.dispose();
        return img;
    }

    private static void draw(BufferedImage img, BitMatrix m, int ox, int oy) {
        for (int y = 0; y < m.getHeight(); y++) {
            for (int x = 0; x < m.getWidth(); x++) {
                img.setRGB(ox + x, oy + y, m.get(x, y) ? 0x000000 : 0xFFFFFF);
            }
        }
    }

    static Path writePng(BufferedImage img, Path file) throws IOException {
        ImageIO.write(img, "png", file.toFile());
        return file;
    }

    /** A complete, valid model answer; override fields as needed. */
    static JsonObject answer() {
        JsonObject a = new JsonObject();
        a.addProperty("label_text", "Layher Stufen Stehleiter 1043.010 LE734255");
        a.addProperty("inspection_marking", "Zeile 1: Jahr 27, Monat 04 angekreuzt");
        a.addProperty("label_found", true);
        a.addProperty("readable", true);
        a.addProperty("manufacturer", "Layher");
        a.addProperty("ladder_type", "STEPLADDER");
        a.addProperty("material", "ALUMINIUM");
        a.addProperty("tread_type", "STEPS");
        a.addProperty("rungs", 10);
        a.addProperty("length_m", 2.5);
        a.addProperty("article_number", "1043.010");
        a.addProperty("ladder_id", "LE734255");
        a.add("purchase_date", com.google.gson.JsonNull.INSTANCE);
        a.addProperty("inspection_grid_empty", false);
        JsonArray marked = new JsonArray();
        marked.add(4);
        a.add("marked_months", marked);
        a.addProperty("next_inspection_year", 2027);
        a.addProperty("next_inspection_month", 4);
        a.addProperty("inspection_confidence", 0.9);
        a.addProperty("id_confidence", 0.9);
        a.add("notes", com.google.gson.JsonNull.INSTANCE);
        return a;
    }

    /** Answer of the locate stage. */
    static JsonObject regions(double[] typeLabel, double[] inspection) {
        return regions(typeLabel, inspection, null);
    }

    /** Answer of the locate stage with serial number box. */
    static JsonObject regions(double[] typeLabel, double[] inspection, double[] serial) {
        JsonObject a = new JsonObject();
        a.add("type_label_box", boxJson(typeLabel));
        a.add("inspection_box", boxJson(inspection));
        a.add("serial_box", boxJson(serial));
        return a;
    }

    private static com.google.gson.JsonElement boxJson(double[] b) {
        if (b == null) {
            return com.google.gson.JsonNull.INSTANCE;
        }
        JsonArray a = new JsonArray();
        for (double d : b) {
            a.add(d);
        }
        return a;
    }

    /** Chat-completions response wrapping an answer. */
    static String response(JsonObject answer) {
        JsonObject message = new JsonObject();
        message.addProperty("role", "assistant");
        message.addProperty("content", answer.toString());
        message.add("refusal", com.google.gson.JsonNull.INSTANCE);
        JsonObject choice = new JsonObject();
        choice.add("message", message);
        choice.addProperty("finish_reason", "stop");
        JsonArray choices = new JsonArray();
        choices.add(choice);
        JsonObject usage = new JsonObject();
        usage.addProperty("prompt_tokens", 1200);
        usage.addProperty("completion_tokens", 150);
        JsonObject root = new JsonObject();
        root.add("choices", choices);
        root.add("usage", usage);
        return root.toString();
    }

    /** Answers from a queue: String = response body, IOException = thrown. Records requests. */
    static final class FakeClient implements VlmClient {
        final Deque<Object> answers = new ArrayDeque<>();
        final java.util.List<String> requests = new java.util.ArrayList<>();

        synchronized FakeClient add(Object o) {
            answers.add(o);
            return this;
        }

        @Override
        public synchronized String complete(String requestJson) throws IOException {
            requests.add(requestJson);
            Object a = answers.poll();
            if (a instanceof IOException e) {
                throw e;
            }
            if (a == null) {
                throw new IOException("no more fake answers");
            }
            return (String) a;
        }
    }
}
