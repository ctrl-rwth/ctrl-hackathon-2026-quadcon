package quadcon.leitstand.map;

/**
 * Map metres <-> image pixels in the ROS map_server convention: origin = pose of the LOWER-LEFT
 * image corner in the map frame, row 0 of the image is the TOP. Pixel (u, v) means the pixel's
 * top-left corner; its centre is (u + 0.5, v + 0.5). The frontend uses the same formulas.
 */
public record MapTransform(double resolution, double originX, double originY, double originYaw, int width, int height) {

    public MapTransform {
        if (!(resolution > 0) || width <= 0 || height <= 0) {
            throw new IllegalArgumentException("ungültige Karte");
        }
    }

    /** Map metres -> continuous pixel coordinates [u, v]. */
    public double[] toPixel(double x, double y) {
        double dx = x - originX;
        double dy = y - originY;
        double c = Math.cos(-originYaw);
        double s = Math.sin(-originYaw);
        double lx = c * dx - s * dy;
        double ly = s * dx + c * dy;
        return new double[] {lx / resolution, height - ly / resolution};
    }

    /** Continuous pixel coordinates -> map metres [x, y]. */
    public double[] toMap(double u, double v) {
        double lx = u * resolution;
        double ly = (height - v) * resolution;
        double c = Math.cos(originYaw);
        double s = Math.sin(originYaw);
        return new double[] {originX + c * lx - s * ly, originY + s * lx + c * ly};
    }

    public double widthM() {
        return width * resolution;
    }

    public double heightM() {
        return height * resolution;
    }
}
