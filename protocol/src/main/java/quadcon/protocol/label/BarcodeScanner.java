package quadcon.protocol.label;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.Binarizer;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.LuminanceSource;
import com.google.zxing.MultiFormatReader;
import com.google.zxing.NotFoundException;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.Result;
import com.google.zxing.common.GlobalHistogramBinarizer;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.multi.GenericMultipleBarcodeReader;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;
import javax.imageio.ImageIO;

/**
 * Reads all barcodes in a photo with ZXing. Deterministic, no AI: a decoded barcode is exact.
 * Tries the image at 12 angles and two sizes, with two binarizers for different lighting.
 *
 * <p>Only formats that occur on ladder labels and carry a check digit or strong framing are enabled:
 * EAN-13 (product code), Code 128 / Code 39 (serial numbers), QR and Data Matrix. Short formats
 * without enough redundancy (UPC-E, EAN-8, Codabar, ITF, Code 93) produced invented codes on
 * enlarged crops of the nesseler photos and are therefore not read.
 */
public final class BarcodeScanner {

    /** One decoded barcode. */
    public record Barcode(String format, String text) {

        private static final Set<String> PRODUCT_FORMATS = Set.of("EAN_13");

        /** EAN/UPC identify the product model, not the individual ladder. */
        public boolean productCode() {
            return PRODUCT_FORMATS.contains(format);
        }
    }

    private static final Map<DecodeHintType, Object> HINTS = new EnumMap<>(DecodeHintType.class);
    private static final Set<BarcodeFormat> HINT_FORMATS = EnumSet.of(BarcodeFormat.EAN_13,
            BarcodeFormat.CODE_128, BarcodeFormat.CODE_39, BarcodeFormat.QR_CODE, BarcodeFormat.DATA_MATRIX);

    static {
        HINTS.put(DecodeHintType.TRY_HARDER, Boolean.TRUE);
        HINTS.put(DecodeHintType.POSSIBLE_FORMATS, HINT_FORMATS);
    }

    public List<Barcode> scan(Path image) throws IOException {
        BufferedImage img = ImageIO.read(image.toFile());
        if (img == null) {
            throw new IOException("kein lesbares Bild: " + image.getFileName());
        }
        return scan(img);
    }

    public List<Barcode> scan(BufferedImage img) {
        Map<String, Barcode> found = new LinkedHashMap<>();
        List<Function<LuminanceSource, Binarizer>> binarizers =
                List.of(HybridBinarizer::new, GlobalHistogramBinarizer::new);
        // 1D barcodes must be roughly horizontal: try every 15 degrees (0..165 covers all
        // orientations, a barcode reads in both directions), at full and half size.
        List<BufferedImage> variants = new ArrayList<>();
        BufferedImage half = scale(img, 0.5);
        for (int deg = 0; deg < 180; deg += 15) {
            variants.add(deg == 0 ? img : rotate(img, deg));
            variants.add(deg == 0 ? half : rotate(half, deg));
        }
        for (BufferedImage variant : variants) {
            LuminanceSource source = luminance(variant);
            for (Function<LuminanceSource, Binarizer> b : binarizers) {
                try {
                    Result[] results = new GenericMultipleBarcodeReader(new MultiFormatReader())
                            .decodeMultiple(new BinaryBitmap(b.apply(source)), HINTS);
                    for (Result r : results) {
                        String text = r.getText() == null ? "" : r.getText().strip();
                        // ZXing reports UPC-A codes found by the EAN-13 reader as UPC_A; not enabled
                        if (!text.isEmpty() && HINT_FORMATS.contains(r.getBarcodeFormat())) {
                            found.putIfAbsent(r.getBarcodeFormat() + ":" + text,
                                    new Barcode(r.getBarcodeFormat().name(), text));
                        }
                    }
                } catch (NotFoundException e) {
                    // nothing found with this variant; try the next one
                }
            }
        }
        return new ArrayList<>(found.values());
    }

    private static LuminanceSource luminance(BufferedImage img) {
        int w = img.getWidth();
        int h = img.getHeight();
        int[] pixels = img.getRGB(0, 0, w, h, null, 0, w);
        return new RGBLuminanceSource(w, h, pixels);
    }

    /** Rotates around the centre onto a white canvas large enough for the whole image. */
    static BufferedImage rotate(BufferedImage img, double degrees) {
        double rad = Math.toRadians(degrees);
        double sin = Math.abs(Math.sin(rad));
        double cos = Math.abs(Math.cos(rad));
        int w = img.getWidth();
        int h = img.getHeight();
        int nw = (int) Math.ceil(w * cos + h * sin);
        int nh = (int) Math.ceil(h * cos + w * sin);
        BufferedImage out = new BufferedImage(nw, nh, BufferedImage.TYPE_INT_RGB);
        java.awt.Graphics2D g = out.createGraphics();
        g.setColor(java.awt.Color.WHITE);
        g.fillRect(0, 0, nw, nh);
        g.setRenderingHint(java.awt.RenderingHints.KEY_INTERPOLATION,
                java.awt.RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        g.translate(nw / 2.0, nh / 2.0);
        g.rotate(rad);
        g.translate(-w / 2.0, -h / 2.0);
        g.drawImage(img, 0, 0, null);
        g.dispose();
        return out;
    }

    static BufferedImage scale(BufferedImage img, double factor) {
        int w = Math.max(1, (int) (img.getWidth() * factor));
        int h = Math.max(1, (int) (img.getHeight() * factor));
        BufferedImage out = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
        java.awt.Graphics2D g = out.createGraphics();
        g.setRenderingHint(java.awt.RenderingHints.KEY_INTERPOLATION,
                java.awt.RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        g.drawImage(img, 0, 0, w, h, null);
        g.dispose();
        return out;
    }
}
