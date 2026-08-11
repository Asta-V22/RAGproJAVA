package com.ragpro;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestTemplate;

/**
 * Minimal configuration class — just exposes a RestTemplate bean.
 *
 * RestTemplate is Spring's HTTP client for making outbound requests.
 * We use it in RagController to forward requests to the Python FastAPI
 * service.  Declaring it as a @Bean here lets Spring inject it into
 * the controller automatically.
 *
 * Why not WebClient?  WebClient is the newer reactive alternative, but
 * RestTemplate is simpler (synchronous, fewer concepts) and perfectly
 * fine for a proxy that makes one outbound call per inbound request.
 */
@Configuration
public class AppConfig {

    @Bean
    public RestTemplate restTemplate() {
        return new RestTemplate();
    }
}
