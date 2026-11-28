package quadcon.leitstand.security;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;
import java.io.IOException;
import java.util.regex.Pattern;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.HandlerInterceptor;
import quadcon.leitstand.config.LeitstandProperties;

/**
 * Access rules for /api: public = health, login, video streams (own token); robot/ML ingestion
 * with the ingest token or a MANAGER session; reading = any session; steering = MANAGER;
 * the emergency stop = any session (it must never be blocked by a role).
 */
@Component
public class AuthInterceptor implements HandlerInterceptor {

    public static final String USER = "user";
    public static final String ROLE = "role";
    private static final Pattern PUBLIC_READ = Pattern.compile(
            "/api/(health|state|events|map(/image)?|ladders(/[^/]+)?|inspections|export|protocols/[^/]+/pdf|evidence/[^/]+)");

    private final AuthService auth;
    private final LeitstandProperties props;

    public AuthInterceptor(AuthService auth, LeitstandProperties props) {
        this.auth = auth;
        this.props = props;
    }

    @Override
    public boolean preHandle(HttpServletRequest req, HttpServletResponse res, Object handler) throws IOException {
        String path = req.getRequestURI();
        String method = req.getMethod();
        if (props.publicDemo()) {
            if (!"GET".equals(method) || !PUBLIC_READ.matcher(path).matches()) {
                return deny(res, 403, "Öffentliche Simulation: nur Lesezugriff");
            }
            req.setAttribute(USER, "Demo-Gast");
            req.setAttribute(ROLE, "VIEWER");
            return true;
        }
        if (path.equals("/api/health") || path.equals("/api/login") || path.equals("/api/logout")
                || path.matches("/api/cameras/sessions/[^/]+/(stream|still)")) {
            return true;
        }
        boolean ingest = "POST".equals(method) && (path.equals("/api/inspections") || path.equals("/api/evidence"));
        if (ingest && auth.ingestAllowed(req.getHeader("Authorization"))) {
            req.setAttribute(USER, "robot");
            req.setAttribute(ROLE, "ROBOT");
            return true;
        }
        HttpSession s = req.getSession(false);
        Object role = s == null ? null : s.getAttribute(ROLE);
        if (role == null) {
            return deny(res, 401, "Nicht angemeldet");
        }
        req.setAttribute(USER, s.getAttribute(USER));
        req.setAttribute(ROLE, role);
        if (path.equals("/api/robot/emergency-stop")) {
            return true;                                   // never blocked by a role
        }
        if ("GET".equals(method)) {
            return true;                                   // reading: every signed-in role
        }
        if (path.matches("/api/cameras/[^/]+/session") || path.matches("/api/cameras/sessions/[^/]+")) {
            return true;                                   // opening/closing one's own video session
        }
        if (path.equals("/api/logout")) {
            return true;
        }
        if (!"MANAGER".equals(role)) {
            return deny(res, 403, "Nur für die Rolle MANAGER");
        }
        return true;
    }

    private static boolean deny(HttpServletResponse res, int status, String title) throws IOException {
        res.setStatus(status);
        res.setContentType("application/problem+json");
        res.setCharacterEncoding("UTF-8");
        res.getWriter().write("{\"type\":\"about:blank\",\"title\":\"" + title + "\",\"status\":" + status + "}");
        return false;
    }
}
