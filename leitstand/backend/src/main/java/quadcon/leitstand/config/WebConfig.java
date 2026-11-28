package quadcon.leitstand.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import quadcon.leitstand.security.AuthInterceptor;

/** API authentication and the allowed origins for local development and the public simulator. */
@Configuration
public class WebConfig implements WebMvcConfigurer {

    private final AuthInterceptor auth;
    private final LeitstandProperties props;

    public WebConfig(AuthInterceptor auth, LeitstandProperties props) {
        this.auth = auth;
        this.props = props;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(auth).addPathPatterns("/api/**");
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        if (props.publicDemo()) {
            if (props.publicOrigin() != null && props.publicOrigin().matches("https://[A-Za-z0-9.-]+")) {
                registry.addMapping("/api/**").allowedOrigins(props.publicOrigin()).allowedMethods("GET");
            }
        } else {
            registry.addMapping("/api/**").allowedOrigins("http://localhost:5173").allowCredentials(true)
                    .allowedMethods("GET", "POST", "PUT", "PATCH", "DELETE");
        }
    }
}
