package com.ragpro;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Entry point for the Spring Boot application.
 *
 * @SpringBootApplication combines three annotations:
 *   - @Configuration  (this class can define @Bean methods)
 *   - @EnableAutoConfiguration  (Spring auto-configures based on classpath)
 *   - @ComponentScan  (finds @Controller, @Bean, etc. in this package)
 *
 * This is the thinnest possible Spring Boot app — it just starts the server
 * and lets RagController handle all incoming requests.
 */
@SpringBootApplication
public class RagApplication {
    public static void main(String[] args) {
        SpringApplication.run(RagApplication.class, args);
    }
}
