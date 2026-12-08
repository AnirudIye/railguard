package com.railguard.scorer.registry;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.LoadedModel;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** Every way the scorer's last gate refuses a model, and the one way it lets one through. */
class ArtifactVerifierTest {

  private static final Path TEST_MODEL = Path.of("build/test-model");
  private static final JsonMapper JSON = JsonMapper.builder().build();

  private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
  private final ArtifactVerifier verifier = new ArtifactVerifier(FeatureSpec.load(), meters);
  private byte[] onnx;
  private byte[] metaJson;
  private String sha;

  @BeforeEach
  void load() throws Exception {
    onnx = Files.readAllBytes(TEST_MODEL.resolve("model.onnx"));
    metaJson = Files.readAllBytes(TEST_MODEL.resolve("model_meta.json"));
    sha = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(onnx));
  }

  private Deployment deployment() {
    return new Deployment("fraud_gbm", 1, "DEPLOYED", sha);
  }

  private VersionMeta meta(String status, byte[] json) {
    return new VersionMeta("fraud_gbm", 1, status, sha, json);
  }

  private double refused(String reason) {
    return meters.counter("railguard_model_refused_total", "reason", reason).count();
  }

  @Test
  void verifiesAndLoadsAGoodModel() throws Exception {
    for (String status : new String[] {"APPROVED", "DEPLOYED"}) {
      try (LoadedModel model = verifier.verify(deployment(), meta(status, metaJson), onnx)) {
        assertThat(model.meta().modelName()).isEqualTo("fraud_gbm");
      }
    }
  }

  @Test
  void oneFlippedByteIsRefusedForSha256() {
    byte[] bad = onnx.clone();
    bad[bad.length / 2] ^= 1;
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", metaJson), bad))
        .isInstanceOf(ModelRefusedException.class)
        .hasMessageContaining("sha256");
    assertThat(refused("sha256")).isEqualTo(1);
  }

  @Test
  void aDeploymentHashThatDisagreesWithTheInventoryIsRefused() {
    Deployment other = new Deployment("fraud_gbm", 1, "DEPLOYED", "0".repeat(64));
    assertThatThrownBy(() -> verifier.verify(other, meta("DEPLOYED", metaJson), onnx))
        .hasMessageContaining("sha256");
    assertThat(refused("sha256")).isEqualTo(1);
  }

  @Test
  void submittedStatusIsRefused() {
    for (String status : new String[] {"SUBMITTED", "REJECTED", "RETIRED"}) {
      assertThatThrownBy(() -> verifier.verify(deployment(), meta(status, metaJson), onnx))
          .hasMessageContaining("status");
    }
    assertThat(refused("status")).isEqualTo(3);
  }

  @Test
  void aStatusRefusalComesBeforeASha256One() {
    byte[] bad = onnx.clone();
    bad[0] ^= 1;
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("SUBMITTED", metaJson), bad))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("status"));
    assertThat(refused("sha256")).isZero();
  }

  @Test
  void metadataThatWontLoadIsRefused() {
    assertThatThrownBy(() ->
            verifier.verify(
                deployment(),
                meta("DEPLOYED", "{}".getBytes(java.nio.charset.StandardCharsets.UTF_8)),
                onnx))
        .hasMessageContaining("meta");
    assertThat(refused("meta")).isEqualTo(1);
  }

  @Test
  void wrongGoldenVectorIsRefusedBySmokeTest() throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    ObjectNode golden = (ObjectNode) edited.withArray("golden_vectors").get(0);
    golden.put("raw", golden.get("raw").doubleValue() + 0.25);
    byte[] bad = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
        .hasMessageContaining("smoke_test");
    assertThat(refused("smoke_test")).isEqualTo(1);
  }
}
