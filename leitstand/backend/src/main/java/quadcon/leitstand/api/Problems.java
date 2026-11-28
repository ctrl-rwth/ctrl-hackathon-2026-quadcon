package quadcon.leitstand.api;

import java.net.URI;
import java.util.List;
import java.util.NoSuchElementException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import quadcon.leitstand.domain.InspectionService;
import quadcon.leitstand.patrol.PatrolService;

/** All errors as RFC 7807 problem details, with a message a person can act on. */
@RestControllerAdvice
public class Problems {

    private static final Logger log = LoggerFactory.getLogger(Problems.class);

    static ResponseEntity<ProblemDetail> problem(int status, String title, List<String> errors) {
        ProblemDetail p = ProblemDetail.forStatus(status);
        p.setType(URI.create("about:blank"));
        p.setTitle(title);
        if (errors != null && !errors.isEmpty()) {
            p.setProperty("errors", errors.stream().map(e -> java.util.Map.of("message", e)).toList());
        }
        return ResponseEntity.status(status).body(p);
    }

    @ExceptionHandler(InspectionService.Rejected.class)
    ResponseEntity<ProblemDetail> rejected(InspectionService.Rejected e) {
        return problem(e.status, e.getMessage(), e.errors);
    }

    @ExceptionHandler(PatrolService.Refused.class)
    ResponseEntity<ProblemDetail> refused(PatrolService.Refused e) {
        return problem(e.status, e.getMessage(), null);
    }

    @ExceptionHandler(NoSuchElementException.class)
    ResponseEntity<ProblemDetail> notFound(NoSuchElementException e) {
        return problem(404, "Nicht gefunden: " + e.getMessage(), null);
    }

    @ExceptionHandler(IllegalArgumentException.class)
    ResponseEntity<ProblemDetail> bad(IllegalArgumentException e) {
        return problem(400, e.getMessage(), null);
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<ProblemDetail> tooLarge(MaxUploadSizeExceededException e) {
        return problem(413, "Datei größer als 15 MB", null);
    }

    @ExceptionHandler(IllegalStateException.class)
    ResponseEntity<ProblemDetail> state(IllegalStateException e) {
        return problem(HttpStatus.CONFLICT.value(), e.getMessage(), null);
    }

    @ExceptionHandler(Exception.class)
    ResponseEntity<ProblemDetail> other(Exception e) {
        log.error("Unerwarteter Fehler", e);
        return problem(500, "Interner Fehler – Details im Server-Log", null);
    }
}
