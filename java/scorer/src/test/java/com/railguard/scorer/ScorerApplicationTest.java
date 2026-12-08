package com.railguard.scorer;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;

@SpringBootTest(
    classes = ScorerApplication.class,
    webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
    // The web layer only (streams tests use Kafka), against a registry-api address that refuses:
    // one try, then rules only, whatever runs on localhost:8081.
    properties = {
      "scorer.streams.enabled=false",
      "scorer.registry.url=http://127.0.0.1:1",
      "scorer.model.startup-attempts=1"
    })
class ScorerApplicationTest {

  @Value("${local.server.port}")
  int port;

  private HttpResponse<String> get(String path) throws Exception {
    try (HttpClient client = HttpClient.newHttpClient()) {
      return client.send(
          HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).build(),
          HttpResponse.BodyHandlers.ofString());
    }
  }

  @Test
  void healthIsUpAndPrometheusIsExposed() throws Exception {
    HttpResponse<String> health = get("/actuator/health");
    assertThat(health.statusCode()).isEqualTo(200);
    assertThat(health.body()).contains("\"status\":\"UP\"");
    assertThat(get("/actuator/prometheus").body())
        .contains("jvm_memory_used_bytes")
        .contains("railguard_rules_only 1.0");
  }
}
