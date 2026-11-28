package quadcon.leitstand.events;

import java.io.IOException;
import java.time.OffsetDateTime;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/**
 * Real-time events for the browsers (Server-Sent Events). Every event gets a consecutive id and
 * stays in a ring buffer, so a browser that reconnects with Last-Event-ID gets what it missed.
 * If the gap is larger than the buffer it gets "snapshot.required" and reloads /api/state.
 */
@Component
public class EventBus {

    private static final Logger log = LoggerFactory.getLogger(EventBus.class);
    static final int BUFFER = 2000;

    /** One event; data is serialised to JSON by Spring. */
    public record Event(long id, String type, OffsetDateTime at, String source, Object data) {
    }

    private final Deque<Event> buffer = new ArrayDeque<>();
    private final List<SseEmitter> emitters = new CopyOnWriteArrayList<>();
    private long nextId = 1;

    public synchronized long lastId() {
        return nextId - 1;
    }

    public Event publish(String type, String source, Object data) {
        Event e;
        synchronized (this) {
            e = new Event(nextId++, type, OffsetDateTime.now(), source, data);
            buffer.addLast(e);
            while (buffer.size() > BUFFER) {
                buffer.removeFirst();
            }
        }
        for (SseEmitter emitter : emitters) {
            send(emitter, e);
        }
        return e;
    }

    /** New browser connection; replays everything after lastEventId if still buffered. */
    public SseEmitter subscribe(Long lastEventId) {
        SseEmitter emitter = new SseEmitter(0L);
        emitter.onCompletion(() -> emitters.remove(emitter));
        emitter.onTimeout(() -> emitters.remove(emitter));
        emitter.onError(t -> emitters.remove(emitter));
        List<Event> replay = new ArrayList<>();
        boolean gap = false;
        synchronized (this) {
            if (lastEventId != null) {
                long oldest = buffer.isEmpty() ? nextId : buffer.peekFirst().id();
                gap = lastEventId + 1 < oldest;
                for (Event e : buffer) {
                    if (e.id() > lastEventId) {
                        replay.add(e);
                    }
                }
            }
            emitters.add(emitter);
        }
        if (gap) {
            send(emitter, new Event(lastId(), "snapshot.required", OffsetDateTime.now(), "real", Map.of()));
        } else {
            replay.forEach(e -> send(emitter, e));
        }
        try {
            emitter.send(SseEmitter.event().comment("connected"));
        } catch (IOException ex) {
            emitters.remove(emitter);
        }
        return emitter;
    }

    /** Heartbeat comment every 15 s keeps proxies from closing idle connections. */
    @org.springframework.scheduling.annotation.Scheduled(fixedRate = 15000)
    public void heartbeat() {
        for (SseEmitter emitter : emitters) {
            try {
                emitter.send(SseEmitter.event().comment("hb"));
            } catch (IOException | IllegalStateException ex) {
                emitters.remove(emitter);
            }
        }
    }

    public int connections() {
        return emitters.size();
    }

    private void send(SseEmitter emitter, Event e) {
        try {
            emitter.send(SseEmitter.event().id(String.valueOf(e.id())).name(e.type()).data(e));
        } catch (IOException | IllegalStateException ex) {
            emitters.remove(emitter);
            log.debug("SSE client gone: {}", ex.getClass().getSimpleName());
        }
    }
}
