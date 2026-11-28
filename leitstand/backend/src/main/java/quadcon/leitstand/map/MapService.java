package quadcon.leitstand.map;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.dataformat.yaml.YAMLFactory;
import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import javax.imageio.ImageIO;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import quadcon.leitstand.config.LeitstandProperties;

/**
 * The map from the mapping team: data/map/map.yaml + the image it names (ROS map_server). Without
 * one, and only when the robot is simulated, the demo site is drawn and marked as simulated.
 */
@Service
public class MapService {

    private static final Logger log = LoggerFactory.getLogger(MapService.class);

    private final LeitstandProperties props;
    private volatile MapTransform transform;
    private volatile byte[] png;
    private volatile Map<String, Object> meta;

    public MapService(LeitstandProperties props) throws IOException {
        this.props = props;
        reload();
    }

    public synchronized void reload() throws IOException {
        Path yaml = props.dataDir().resolve("map").resolve("map.yaml");
        if (Files.isRegularFile(yaml)) {
            JsonNode m = new ObjectMapper(new YAMLFactory()).readTree(yaml.toFile());
            Path image = yaml.getParent().resolve(m.path("image").asText("map.png")).normalize();
            if (!image.startsWith(yaml.getParent())) {
                throw new IOException("Kartenbild außerhalb des Kartenordners");
            }
            BufferedImage img = ImageIO.read(image.toFile());
            if (img == null) {
                throw new IOException("Kartenbild nicht lesbar: " + image.getFileName());
            }
            JsonNode o = m.path("origin");
            transform = new MapTransform(m.path("resolution").asDouble(), o.path(0).asDouble(), o.path(1).asDouble(),
                    o.path(2).asDouble(), img.getWidth(), img.getHeight());
            png = toPng(img);
            meta = meta(transform, m.path("occupied_thresh").asDouble(0.65), m.path("free_thresh").asDouble(0.25),
                    m.path("negate").asInt(0), "real");
            log.info("Karte geladen: {} ({} x {} px, {} m/px)", image.getFileName(), img.getWidth(), img.getHeight(),
                    transform.resolution());
        } else if (props.simulated()) {
            transform = new MapTransform(DemoSite.RESOLUTION, DemoSite.ORIGIN_X, DemoSite.ORIGIN_Y, 0,
                    DemoSite.SIZE_PX, DemoSite.SIZE_PX);
            png = toPng(drawDemo(transform));
            meta = meta(transform, 0.65, 0.25, 0, "simulated");
            log.info("Keine Karte in {}: Demo-Baustelle (SIMULATION)", yaml.getParent());
        } else {
            transform = null;
            png = null;
            meta = null;
            log.warn("Keine Karte in {} – Mapping-Team liefert map.yaml + map.png", yaml.getParent());
        }
    }

    public MapTransform transform() {
        return transform;
    }

    public byte[] png() {
        return png;
    }

    public Map<String, Object> meta() {
        return meta;
    }

    private static Map<String, Object> meta(MapTransform t, double occ, double free, int negate, String source) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("resolution", t.resolution());
        m.put("origin", List.of(t.originX(), t.originY(), t.originYaw()));
        m.put("width", t.width());
        m.put("height", t.height());
        m.put("occupiedThresh", occ);
        m.put("freeThresh", free);
        m.put("negate", negate);
        m.put("imageUrl", "/api/map/image");
        m.put("source", source);
        return m;
    }

    /** Occupancy-grid look: free = light grey, occupied = dark, outside = mid grey. */
    static BufferedImage drawDemo(MapTransform t) {
        BufferedImage img = new BufferedImage(t.width(), t.height(), BufferedImage.TYPE_BYTE_GRAY);
        Graphics2D g = img.createGraphics();
        g.setColor(new Color(205, 205, 205));
        g.fillRect(0, 0, t.width(), t.height());
        double[] a = t.toPixel(0, 10);
        double[] b = t.toPixel(10, 0);
        g.setColor(new Color(254, 254, 254));
        g.fillRect((int) a[0], (int) a[1], (int) (b[0] - a[0]), (int) (b[1] - a[1]));
        g.setColor(Color.BLACK);
        for (DemoSite.Box box : DemoSite.OBSTACLES) {
            double[] p = t.toPixel(box.x0(), box.y1());
            double[] q = t.toPixel(box.x1(), box.y0());
            g.fillRect((int) Math.floor(p[0]), (int) Math.floor(p[1]), (int) Math.ceil(q[0] - p[0]),
                    (int) Math.ceil(q[1] - p[1]));
        }
        g.dispose();
        return img;
    }

    private static byte[] toPng(BufferedImage img) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        ImageIO.write(img, "png", bos);
        return bos.toByteArray();
    }
}
