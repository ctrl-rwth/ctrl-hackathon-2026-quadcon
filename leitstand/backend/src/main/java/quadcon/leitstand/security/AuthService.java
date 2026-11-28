package quadcon.leitstand.security;

import java.security.MessageDigest;
import java.security.SecureRandom;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import quadcon.leitstand.config.LeitstandProperties;

/** PIN login (VIEWER / MANAGER) and the ingest token for robot and ML services. */
@Service
public class AuthService {

    private static final Logger log = LoggerFactory.getLogger(AuthService.class);
    static final int MAX_ATTEMPTS_PER_MINUTE = 5;

    public enum Role { VIEWER, MANAGER }

    private final String viewerPin;
    private final String managerPin;
    private final String ingestToken;
    private final Map<String, Deque<Instant>> attempts = new ConcurrentHashMap<>();

    public AuthService(LeitstandProperties props) {
        SecureRandom rnd = new SecureRandom();
        viewerPin = orRandom(props.viewerPin(), rnd, 6, "LEITSTAND_VIEWER_PIN");
        managerPin = orRandom(props.managerPin(), rnd, 6, "LEITSTAND_MANAGER_PIN");
        String t = props.ingestToken();
        if (t == null || t.isBlank()) {
            byte[] b = new byte[18];
            rnd.nextBytes(b);
            t = java.util.HexFormat.of().formatHex(b);
            log.warn("LEITSTAND_INGEST_TOKEN nicht gesetzt – für diesen Start erzeugt: {}", t);
        }
        ingestToken = t;
    }

    private static String orRandom(String v, SecureRandom rnd, int digits, String name) {
        if (v != null && !v.isBlank()) {
            return v.strip();
        }
        String pin = String.format("%0" + digits + "d", rnd.nextInt((int) Math.pow(10, digits)));
        log.warn("{} nicht gesetzt – für diesen Start erzeugt: {}", name, pin);
        return pin;
    }

    /** @return the role, or null if the PIN is wrong. Throws if too many attempts from this client. */
    public Role login(String client, String pin) {
        Deque<Instant> d = attempts.computeIfAbsent(client, k -> new ArrayDeque<>());
        synchronized (d) {
            Instant minuteAgo = Instant.now().minusSeconds(60);
            while (!d.isEmpty() && d.peekFirst().isBefore(minuteAgo)) {
                d.removeFirst();
            }
            if (d.size() >= MAX_ATTEMPTS_PER_MINUTE) {
                throw new IllegalStateException("Zu viele Anmeldeversuche – bitte eine Minute warten");
            }
            d.addLast(Instant.now());
        }
        if (equal(pin, managerPin)) {
            return Role.MANAGER;
        }
        if (equal(pin, viewerPin)) {
            return Role.VIEWER;
        }
        return null;
    }

    public boolean ingestAllowed(String authorization) {
        return authorization != null && authorization.startsWith("Bearer ")
                && equal(authorization.substring(7).strip(), ingestToken);
    }

    private static boolean equal(String a, String b) {
        return a != null && b != null && MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }
}
