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
    // The web layer only (streams tests use Kafka); with no registry-api, one try, then rules only.
    properties = {"scorer.streams.enabled=false", "scorer.model.startup-attempts=1"})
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
    assertThat(get("/actuator/prometheus").body()).contains("jvm_memory_used_bytes");
  }
}
