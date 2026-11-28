package quadcon.leitstand.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.file.Files;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import quadcon.leitstand.robot.MockRobotGateway;
import quadcon.leitstand.robot.RobotGateway;
import quadcon.leitstand.robot.RosbridgeRobotGateway;
import quadcon.leitstand.store.Store;

/** Picks the robot adapter from leitstand.robot-gateway (mock | rosbridge); demo mode always uses the simulator. */
@Configuration
public class RobotConfig {

    @Bean
    RobotGateway robotGateway(LeitstandProperties props, Store store, ObjectMapper json) {
        if (props.publicDemo() && (!props.demoMode() || props.telegram()
                || Files.exists(store.dataDir().resolve("map/map.yaml"))
                || store.inspections(null).stream().anyMatch(n -> !"simulated".equals(n.path("source").asText())))) {
            throw new IllegalStateException("Öffentlicher Modus benötigt Demo-Modus, separate Demo-Daten und deaktiviertes Telegram");
        }
        if (!props.demoMode() && "rosbridge".equalsIgnoreCase(props.robotGateway())) {
            if (props.rosbridgeUrl() == null || props.rosbridgeUrl().isBlank()) {
                throw new IllegalStateException("ROBOT_ROSBRIDGE_URL fehlt (z. B. ws://jetson:9090)");
            }
            return new RosbridgeRobotGateway(props.rosbridgeUrl(), json);
        }
        return new MockRobotGateway(store, json);
    }
}
