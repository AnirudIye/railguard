package com.railguard.scorer.metrics;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.registry.ArtifactVerifier;
import com.railguard.scorer.registry.Deployment;
import com.railguard.scorer.registry.ModelSync;
import com.railguard.scorer.registry.RegistryClient;
import com.railguard.scorer.registry.RegistryUnavailableException;
import com.railguard.scorer.registry.VersionMeta;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.Status;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** Ready only once the first model sync has settled on a champion or rules only (spec 12.5). */
class ModelReadinessIndicatorTest {

  private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
  private final ModelHolder holder = new ModelHolder(meters, Duration.ofMillis(200));
  private ModelSync sync;

  @AfterEach
  void close() {
    sync.close();
    holder.close();
  }

  private Health health(RegistryClient registry) {
    sync =
        new ModelSync(
            registry,
            new ArtifactVerifier(FeatureSpec.load(), meters),
            holder,
            new ScorerProperties.Model(
                Duration.ofMillis(200), false, Duration.ofSeconds(30), 1, Duration.ofMillis(10)));
    return new ModelReadinessIndicator(sync, holder).health();
  }

  @Test
  void pendingBeforeTheFirstSync() {
    Health health = health(new Down());
    assertThat(health.getStatus()).isEqualTo(Status.DOWN);
    assertThat(health.getDetails()).containsEntry("model", "pending");
  }

  @Test
  void rulesOnlyWhenRegistryApiNeverAnswers() throws Exception {
    health(new Down());
    sync.start();
    Health health = new ModelReadinessIndicator(sync, holder).health();
    assertThat(health.getStatus()).isEqualTo(Status.UP);
    assertThat(health.getDetails()).containsEntry("model", "rules-only");
  }

  @Test
  void namesTheChampionOnceLoaded() throws Exception {
    health(new WithChampion(3));
    sync.start();
    Health health = new ModelReadinessIndicator(sync, holder).health();
    assertThat(health.getStatus()).isEqualTo(Status.UP);
    assertThat(health.getDetails()).containsEntry("model", "fraud_gbm v3");
  }

  private static class Down extends RegistryClient {
    Down() {
      super(URI.create("http://unused.invalid"), "fraud_gbm", Duration.ofSeconds(1));
    }

    @Override
    public Optional<Deployment> champion() throws RegistryUnavailableException {
      throw new RegistryUnavailableException("registry-api is down");
    }

    @Override
    public Optional<Deployment> shadow() throws RegistryUnavailableException {
      throw new RegistryUnavailableException("registry-api is down");
    }
  }

  /** Serves the test model built by the Python side (build/test-model) as the champion. */
  private static final class WithChampion extends RegistryClient {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private final int version;
    private final byte[] onnx;
    private final byte[] meta;
    private final String sha;

    WithChampion(int version) throws Exception {
      super(URI.create("http://unused.invalid"), "fraud_gbm", Duration.ofSeconds(1));
      this.version = version;
      this.onnx = Files.readAllBytes(Path.of("build/test-model/model.onnx"));
      ObjectNode node =
          (ObjectNode)
              JSON.readTree(Files.readAllBytes(Path.of("build/test-model/model_meta.json")));
      node.put("version", version);
      this.meta = JSON.writeValueAsBytes(node);
      this.sha = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(onnx));
    }

    @Override
    public Optional<Deployment> champion() {
      return Optional.of(new Deployment("fraud_gbm", version, "DEPLOYED", sha));
    }

    @Override
    public Optional<Deployment> shadow() {
      return Optional.empty();
    }

    @Override
    public VersionMeta meta(int v) {
      return new VersionMeta("fraud_gbm", v, "DEPLOYED", sha, meta);
    }

    @Override
    public byte[] artifact(int v) {
      return onnx.clone();
    }
  }
}
