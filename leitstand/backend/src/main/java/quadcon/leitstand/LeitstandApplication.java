package quadcon.leitstand;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.scheduling.annotation.EnableScheduling;

/** Ladder Guardian: web control room for the ladder inspection robot. */
@SpringBootApplication
@ConfigurationPropertiesScan
@EnableScheduling
public class LeitstandApplication {

    public static void main(String[] args) {
        SpringApplication.run(LeitstandApplication.class, args);
    }
}
