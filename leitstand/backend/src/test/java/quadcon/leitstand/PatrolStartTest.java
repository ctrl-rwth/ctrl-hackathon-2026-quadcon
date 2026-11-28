package quadcon.leitstand;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import quadcon.leitstand.patrol.PatrolService;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE, properties = {
        "leitstand.demo-mode=true", "leitstand.seed-demo=false", "leitstand.telegram=false", "debug=false"
})
class PatrolStartTest {

    @TempDir
    static Path dataDir;

    @DynamicPropertySource
    static void useTemporaryStore(DynamicPropertyRegistry properties) {
        properties.add("leitstand.data-dir", () -> dataDir.toString());
    }

    @Autowired
    PatrolService patrol;

    @Test
    void idleRobotPassesPreflightAndStartsPatrol() {
        assertTrue(patrol.preflight().ok());
        assertEquals("RUNNING", patrol.start("all", null, null, "manager").get("state"));
        assertFalse(patrol.preflight().ok());
        assertEquals("ABORTED", patrol.abort("manager").get("state"));
    }
}
