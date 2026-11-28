package quadcon.leitstand.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** Everything configurable, from application.yml and environment variables. Secrets only from the environment. */
@ConfigurationProperties("leitstand")
public record LeitstandProperties(
        Path dataDir,
        boolean demoMode,
        String robotGateway,
        String rosbridgeUrl,
        String videoBase,
        String baseUrl,
        String location,
        String viewerPin,
        String managerPin,
        String ingestToken,
        double minConfidence,
        double minBatteryPercent,
        double minLocalizationQuality,
        boolean telegram,
        boolean publicDemo,
        String publicOrigin,
        boolean seedDemo) {

    public boolean simulated() {
        return demoMode || "mock".equalsIgnoreCase(robotGateway);
    }
}
