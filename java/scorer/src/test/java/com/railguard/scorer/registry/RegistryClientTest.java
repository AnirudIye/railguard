package com.railguard.scorer.registry;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** The client against a JDK HttpServer stub: what each answer means (plan D9, Review Focus 2). */
class RegistryClientTest {

  private HttpServer server;
  private RegistryClient client;
  private final CountDownLatch stall = new CountDownLatch(1);

  @BeforeEach
  void start() throws IOException {
    server =
        HttpServer.create(new InetSocketAddress(java.net.InetAddress.getLoopbackAddress(), 0), 0);
    server.setExecutor(Executors.newCachedThreadPool());
    server.start();
    client = clientFor(server.getAddress().getPort(), Duration.ofSeconds(2));
  }

  @AfterEach
  void stop() {
    stall.countDown();
    server.stop(0);
  }

  private static RegistryClient clientFor(int port, Duration timeout) {
    return new RegistryClient(URI.create("http://127.0.0.1:" + port), "fraud_gbm", timeout);
  }

  private void serve(String path, int status, String body) {
    serve(path, status, body.getBytes(StandardCharsets.UTF_8));
  }

  private void serve(String path, int status, byte[] body) {
    server.createContext(
        path,
        exchange -> {
          exchange.sendResponseHeaders(status, body.length == 0 ? -1 : body.length);
          if (body.length > 0) {
            exchange.getResponseBody().write(body);
          }
          exchange.close();
        });
  }

  private static final String DEPLOYMENT =
      "{\"model_name\":\"fraud_gbm\",\"version\":3,\"status\":\"DEPLOYED\","
          + "\"artifact_sha256\":\"abc\",\"deployed_at\":\"2026-12-07T10:00:00Z\"}";

  @Test
  void championAndShadowAreParsedFromA200() throws Exception {
    serve("/models/fraud_gbm/champion", 200, DEPLOYMENT);
    serve("/models/fraud_gbm/shadow", 200, DEPLOYMENT.replace("\"version\":3", "\"version\":4"));
    assertThat(client.champion()).contains(new Deployment("fraud_gbm", 3, "DEPLOYED", "abc"));
    assertThat(client.shadow().orElseThrow().version()).isEqualTo(4);
  }

  @Test
  void championIsEmptyOn404AndUnavailableOn503() throws Exception {
    serve("/models/fraud_gbm/champion", 404, "{\"detail\":\"none\"}");
    serve("/models/fraud_gbm/shadow", 503, "{\"detail\":\"no schema yet\"}");
    assertThat(client.champion()).isEmpty();
    assertThatThrownBy(() -> client.shadow()).isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void shadowIsEmptyOn404() throws Exception {
    serve("/models/fraud_gbm/shadow", 404, "{\"detail\":\"none\"}");
    assertThat(client.shadow()).isEmpty();
  }

  @Test
  void aBodyThatStallsAfterTheHeadersTimesOutAsUnavailable() {
    server.createContext(
        "/models/fraud_gbm/versions/3/artifact",
        exchange -> {
          try {
            exchange.sendResponseHeaders(200, 1000);
            exchange.getResponseBody().flush();
            stall.await(10, TimeUnit.SECONDS);
          } catch (InterruptedException | IOException ignored) {
            // the client gave up, as intended
          }
          exchange.close();
        });
    RegistryClient quick = clientFor(server.getAddress().getPort(), Duration.ofMillis(300));
    long start = System.nanoTime();
    assertThatThrownBy(() -> quick.artifact(3)).isInstanceOf(RegistryUnavailableException.class);
    assertThat(Duration.ofNanos(System.nanoTime() - start)).isLessThan(Duration.ofSeconds(3));
  }

  @Test
  void theModelNameIsEncodedInThePath() throws Exception {
    AtomicReference<String> seen = new AtomicReference<>();
    server.createContext(
        "/",
        exchange -> {
          seen.set(exchange.getRequestURI().getRawPath());
          exchange.sendResponseHeaders(404, -1);
          exchange.close();
        });
    new RegistryClient(
            URI.create("http://127.0.0.1:" + server.getAddress().getPort()),
            "a b/c",
            Duration.ofSeconds(2))
        .champion();
    assertThat(seen.get()).isEqualTo("/models/a%20b%2Fc/champion");
  }

  @Test
  void garbageBodyIsUnavailableNotEmpty() {
    serve("/models/fraud_gbm/champion", 200, "<html>not json</html>");
    serve("/models/fraud_gbm/shadow", 200, "{\"model_name\":\"fraud_gbm\"}"); // fields missing
    assertThatThrownBy(() -> client.champion()).isInstanceOf(RegistryUnavailableException.class);
    assertThatThrownBy(() -> client.shadow()).isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void anAnswerAboutAnotherModelOrVersionIsUnavailable() {
    String other = DEPLOYMENT.replace("fraud_gbm", "credit_default");
    String meta = DEPLOYMENT.replace("}", ",\"meta\":{}}"); // of version 3
    serve("/models/fraud_gbm/champion", 200, other);
    serve("/models/fraud_gbm/versions/3/meta", 200, other.replace("}", ",\"meta\":{}}"));
    serve("/models/fraud_gbm/versions/4/meta", 200, meta);
    assertThatThrownBy(() -> client.champion())
        .isInstanceOf(RegistryUnavailableException.class)
        .hasMessageContaining("credit_default");
    assertThatThrownBy(() -> client.meta(3)).isInstanceOf(RegistryUnavailableException.class);
    assertThatThrownBy(() -> client.meta(4))
        .isInstanceOf(RegistryUnavailableException.class)
        .hasMessageContaining("v3");
  }

  @Test
  void aServerErrorIsUnavailable() {
    serve("/models/fraud_gbm/champion", 500, "boom");
    assertThatThrownBy(() -> client.champion()).isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void aRefusedConnectionIsUnavailable() {
    int port = server.getAddress().getPort();
    server.stop(0);
    assertThatThrownBy(() -> clientFor(port, Duration.ofSeconds(2)).champion())
        .isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void aSlowAnswerTimesOutAsUnavailable() {
    server.createContext(
        "/models/fraud_gbm/champion",
        exchange -> {
          try {
            Thread.sleep(1500);
            exchange.sendResponseHeaders(200, -1);
          } catch (InterruptedException | IOException ignored) {
            // the client gave up, as intended
          }
          exchange.close();
        });
    RegistryClient quick = clientFor(server.getAddress().getPort(), Duration.ofMillis(200));
    assertThatThrownBy(quick::champion).isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void metaCarriesTheModelMetaObjectAsBytes() throws Exception {
    serve(
        "/models/fraud_gbm/versions/3/meta",
        200,
        "{\"model_name\":\"fraud_gbm\",\"version\":3,\"status\":\"APPROVED\","
            + "\"artifact_sha256\":\"abc\",\"meta\":{\"t_hold\":0.4}}");
    VersionMeta m = client.meta(3);
    assertThat(m.status()).isEqualTo("APPROVED");
    assertThat(new String(m.metaJson(), StandardCharsets.UTF_8)).isEqualTo("{\"t_hold\":0.4}");
  }

  @Test
  void aMissingMetaOrArtifactIsUnavailable() {
    serve("/models/fraud_gbm/versions/3/meta", 404, "{}");
    serve("/models/fraud_gbm/versions/3/artifact", 404, "{}");
    assertThatThrownBy(() -> client.meta(3)).isInstanceOf(RegistryUnavailableException.class);
    assertThatThrownBy(() -> client.artifact(3)).isInstanceOf(RegistryUnavailableException.class);
  }

  @Test
  void artifactBytesComeBackAsServed() throws Exception {
    byte[] bytes = {0, 1, 2, (byte) 255};
    serve("/models/fraud_gbm/versions/3/artifact", 200, bytes);
    assertThat(client.artifact(3)).isEqualTo(bytes);
  }
}
