package quadcon.leitstand.config;

import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;

/** Client-side routes when Spring serves the built website. */
@Controller
public class FrontendRoutes {

    @GetMapping({"/uebersicht", "/leitern", "/rundgaenge", "/protokolle", "/ereignisse"})
    String frontend() {
        return "forward:/index.html";
    }
}
