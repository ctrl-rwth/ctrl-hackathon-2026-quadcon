package quadcon.leitstand;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.context.annotation.Bean;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.leitstand.domain.InspectionService;
import quadcon.leitstand.robot.MockRobotGateway;
import quadcon.leitstand.robot.RobotGateway;

/** Ladder Guardian: web control room for the ladder inspection robot. */
@SpringBootApplication
@ConfigurationPropertiesScan
@EnableScheduling
public class LeitstandApplication {

    @Bean
    ApplicationRunner seedDemo(LeitstandProperties props, RobotGateway gateway, InspectionService inspections) {
        return args -> {
            if (props.demoMode() && props.seedDemo() && gateway instanceof MockRobotGateway simulator) {
                simulator.seedInspections(inspections);
            }
        };
    }

    public static void main(String[] args) {
        SpringApplication.run(LeitstandApplication.class, args);
    }
}
