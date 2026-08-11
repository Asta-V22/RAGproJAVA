package com.ragpro;

import org.springframework.http.*;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.core.io.ByteArrayResource;

/**
 * RagController — the ONLY controller in this Spring Boot app.
 *
 * Its entire job is to proxy requests from the React frontend (port 3000)
 * to the Python FastAPI service (port 8000) and return the response.
 * There is NO business logic here — no data transformation, no validation
 * beyond what Spring does automatically.
 *
 * Why have this proxy at all?  In production you'd want a single backend
 * origin for the frontend to call, and Spring Boot can add auth, rate
 * limiting, etc. later without changing the Python service.
 *
 * Data flow:
 *   React (:3000) → this controller (:8080) → FastAPI (:8000)
 */
@RestController
@RequestMapping("/api")
@CrossOrigin(origins = "http://localhost:5173")
public class RagController {

    // Base URL of the Python FastAPI service
    private static final String FASTAPI_BASE = "http://localhost:8000";

    // Injected by Spring from the @Bean in AppConfig
    private final RestTemplate restTemplate;

    public RagController(RestTemplate restTemplate) {
        this.restTemplate = restTemplate;
    }

    /**
     * POST /api/upload — Forward file upload to FastAPI.
     *
     * This is the trickiest proxy endpoint because we need to re-package
     * the MultipartFile objects into a new multipart request for RestTemplate.
     * Spring already parsed the incoming multipart; now we rebuild it.
     *
     * @param files One or more files from the React upload form
     * @return The JSON response from FastAPI (list of {filename, file_type, chunks_added})
     */
    @PostMapping("/upload")
    public ResponseEntity<String> uploadFiles(@RequestParam("files") MultipartFile[] files) {
        try {
            // Build a new multipart body to send to FastAPI
            MultiValueMap<String, Object> body = new LinkedMultiValueMap<>();

            for (MultipartFile file : files) {
                // ByteArrayResource wraps the file bytes so RestTemplate can
                // include them in the multipart request.  We override getFilename()
                // because FastAPI needs the original filename to detect the extension.
                ByteArrayResource resource = new ByteArrayResource(file.getBytes()) {
                    @Override
                    public String getFilename() {
                        return file.getOriginalFilename();
                    }
                };
                // "files" is the form field name that FastAPI's UploadFile expects
                body.add("files", resource);
            }

            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.MULTIPART_FORM_DATA);

            HttpEntity<MultiValueMap<String, Object>> requestEntity =
                    new HttpEntity<>(body, headers);

            // Forward to FastAPI and return whatever it sends back
            ResponseEntity<String> response = restTemplate.exchange(
                    FASTAPI_BASE + "/rag/upload",
                    HttpMethod.POST,
                    requestEntity,
                    String.class
            );

            return ResponseEntity.status(response.getStatusCode()).body(response.getBody());

        } catch (Exception e) {
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                    .body("{\"error\": \"" + e.getMessage() + "\"}");
        }
    }

    /**
     * POST /api/ask — Forward a question to FastAPI.
     *
     * The request body is a JSON object like {"query": "...", "top_k": 5}.
     * We pass it through unchanged — Spring doesn't need to parse it.
     *
     * @param requestBody The raw JSON string from React
     * @return The JSON response from FastAPI (answer + sources)
     */
    @PostMapping("/ask")
    public ResponseEntity<String> askQuestion(@RequestBody String requestBody) {
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);

            HttpEntity<String> requestEntity = new HttpEntity<>(requestBody, headers);

            ResponseEntity<String> response = restTemplate.exchange(
                    FASTAPI_BASE + "/rag/ask",
                    HttpMethod.POST,
                    requestEntity,
                    String.class
            );

            return ResponseEntity.status(response.getStatusCode()).body(response.getBody());

        } catch (Exception e) {
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                    .body("{\"error\": \"" + e.getMessage() + "\"}");
        }
    }

    /**
     * GET /api/documents — Forward document list request to FastAPI.
     *
     * Simplest endpoint: no body, just a GET that returns the list of
     * uploaded files and their chunk counts.
     *
     * @return The JSON response from FastAPI ({documents: [{source_file, chunk_count}]})
     */
    @GetMapping("/documents")
    public ResponseEntity<String> listDocuments() {
        try {
            ResponseEntity<String> response = restTemplate.getForEntity(
                    FASTAPI_BASE + "/rag/documents",
                    String.class
            );

            return ResponseEntity.status(response.getStatusCode()).body(response.getBody());

        } catch (Exception e) {
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                    .body("{\"error\": \"" + e.getMessage() + "\"}");
        }
    }
}
