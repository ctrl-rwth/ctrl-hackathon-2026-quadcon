package quadcon.protocol.label;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class BarcodeScannerTest {

    private final BarcodeScanner scanner = new BarcodeScanner();

    @TempDir
    Path dir;

    private static boolean has(List<BarcodeScanner.Barcode> codes, String text) {
        return codes.stream().anyMatch(c -> c.text().equals(text));
    }

    @Test
    void readsSerialAndEan() {
        var codes = scanner.scan(LabelTestData.labelImage("LE734255", "4035209906149"));
        assertTrue(has(codes, "LE734255"), codes.toString());
        assertTrue(has(codes, "4035209906149"), codes.toString());
        var serial = codes.stream().filter(c -> c.text().equals("LE734255")).findFirst().orElseThrow();
        var ean = codes.stream().filter(c -> c.text().equals("4035209906149")).findFirst().orElseThrow();
        assertFalse(serial.productCode());
        assertTrue(ean.productCode());
    }

    @Test
    void readsTiltedAndVerticalBarcodes() {
        BufferedImage label = LabelTestData.labelImage("LE734255", null);
        assertTrue(has(scanner.scan(BarcodeScanner.rotate(label, 25)), "LE734255"), "25 degrees");
        assertTrue(has(scanner.scan(BarcodeScanner.rotate(label, 90)), "LE734255"), "90 degrees");
    }

    @Test
    void emptyImageGivesNothing() {
        assertTrue(scanner.scan(LabelTestData.labelImage(null, null)).isEmpty());
    }

    @Test
    void fileThatIsNoImageFails() throws IOException {
        Path junk = Files.write(dir.resolve("x.jpg"), new byte[] {1, 2, 3});
        assertThrows(IOException.class, () -> scanner.scan(junk));
    }

    @Test
    void readsFromFile() throws IOException {
        Path p = LabelTestData.writePng(LabelTestData.labelImage("LE1", null), dir.resolve("l.png"));
        assertEquals("LE1", scanner.scan(p).get(0).text());
    }
}
