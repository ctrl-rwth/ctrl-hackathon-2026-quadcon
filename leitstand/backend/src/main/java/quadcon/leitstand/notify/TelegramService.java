package quadcon.leitstand.notify;

import jakarta.annotation.PreDestroy;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.protocol.output.TelegramNotifier;
import quadcon.protocol.rules.LadderResult;

/**
 * Telegram via the protocol's {@link TelegramNotifier} (text → PDF → photos, async, errors only
 * logged). On only with LEITSTAND_TELEGRAM=true and TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in the
 * environment. Simulated data always carries "[SIMULATION]". OK arrives silently, NOT OK with sound.
 */
@Service
public class TelegramService {

    private static final Logger log = LoggerFactory.getLogger(TelegramService.class);

    private final LeitstandProperties props;
    private final TelegramNotifier notifier;
    private final String state;

    public TelegramService(LeitstandProperties props) {
        this.props = props;
        TelegramNotifier n = null;
        String s;
        if (!props.telegram()) {
            s = "DISABLED";
        } else {
            List<String> problems = new ArrayList<>();
            n = TelegramNotifier.fromEnvironment(System.getenv(), problems, e -> log.warn("Telegram: {}", e));
            s = n == null ? "NOT_CONFIGURED" : "CONFIGURED";
            problems.forEach(p -> log.warn("Telegram: {}", p));
        }
        this.notifier = n;
        this.state = s;
        log.info("Telegram: {}", s);
    }

    /** CONFIGURED, NOT_CONFIGURED, DISABLED or FAILING. */
    public String state() {
        return notifier != null && !notifier.errors().isEmpty() ? "FAILING" : state;
    }

    public void ladderInspected(LadderResult r, Path pdf, boolean simulated, String path) {
        if (notifier == null) {
            return;
        }
        String link = props.baseUrl() == null || props.baseUrl().isBlank() ? null : props.baseUrl() + "/#" + path;
        notifier.notifyLadderAsync(r, pdf, props.location(), new TelegramNotifier.Extras(simulated, link, true));
    }

    public void patrolFinished(List<LadderResult> results, boolean simulated) {
        if (notifier == null || results.isEmpty() || simulated) {
            return;                // the overview has no SIMULATION marker: simulated runs send only the single ladders
        }
        notifier.notifySummaryAsync(results, java.time.LocalDate.now());
    }

    @PreDestroy
    void close() {
        if (notifier != null) {
            notifier.awaitSent(java.time.Duration.ofSeconds(20));
            notifier.close();
        }
    }
}
