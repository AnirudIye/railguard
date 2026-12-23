package com.railguard.scorer.registry;

import static java.nio.charset.StandardCharsets.ISO_8859_1;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mockStatic;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.GoldenSmokeTest;
import com.railguard.scorer.model.LoadedModel;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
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

  private final ListAppender<ILoggingEvent> logs = new ListAppender<>();
  private final ch.qos.logback.classic.Logger logger =
      (ch.qos.logback.classic.Logger) LoggerFactory.getLogger(ArtifactVerifier.class);

  @AfterEach
  void detach() {
    logger.detachAppender(logs);
  }

  @BeforeEach
  void load() throws Exception {
    onnx = Files.readAllBytes(TEST_MODEL.resolve("model.onnx"));
    metaJson = Files.readAllBytes(TEST_MODEL.resolve("model_meta.json"));
    logs.start();
    logger.addAppender(logs);
    sha = sha256(onnx);
  }

  private static String sha256(byte[] bytes) throws Exception {
    return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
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
  void registersEveryRefusalReasonAtZeroBeforeAnyRefusal() {
    for (String reason : new String[] {"status", "sha256", "meta", "smoke_test"}) {
      assertThat(
              meters.get("railguard_model_refused_total").tag("reason", reason).counter().count())
          .as(reason)
          .isZero();
    }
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
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("sha256"));
    assertThat(refused("sha256")).isEqualTo(1);
  }

  @Test
  void aDeploymentHashThatDisagreesWithTheInventoryIsRefused() {
    Deployment other = new Deployment("fraud_gbm", 1, "DEPLOYED", "0".repeat(64));
    assertThatThrownBy(() -> verifier.verify(other, meta("DEPLOYED", metaJson), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("sha256"));
    assertThat(refused("sha256")).isEqualTo(1);
  }

  @Test
  void submittedStatusIsRefused() {
    for (String status : new String[] {"SUBMITTED", "REJECTED", "RETIRED"}) {
      assertThatThrownBy(() -> verifier.verify(deployment(), meta(status, metaJson), onnx))
          .isInstanceOfSatisfying(
              ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("status"));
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
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("meta"));
    assertThat(refused("meta")).isEqualTo(1);
  }

  @Test
  void wrongGoldenVectorIsRefusedBySmokeTest() throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    ObjectNode golden = (ObjectNode) edited.withArray("golden_vectors").get(0);
    golden.put("raw", golden.get("raw").doubleValue() + 0.25);
    byte[] bad = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("smoke_test"));
    assertThat(refused("smoke_test")).isEqualTo(1);
  }

  @Test
  void aMetaHashThatDisagreesWithTheDeploymentIsRefused() {
    VersionMeta other = new VersionMeta("fraud_gbm", 1, "DEPLOYED", "0".repeat(64), metaJson);
    assertThatThrownBy(() -> verifier.verify(deployment(), other, onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("sha256"));
    assertThat(refused("sha256")).isEqualTo(1);
  }

  @Test
  void aMetaOnnxSha256ThatDisagreesWithTheBytesIsRefusedAsMeta() throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    edited.put("onnx_sha256", "0".repeat(64));
    byte[] bad = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("meta"));
    assertThat(refused("meta")).isEqualTo(1);
    assertThat(refused("sha256")).isZero();
  }

  @Test
  void aSmokeTestThatThrowsIsRefusedAsSmokeTest() throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    // a golden vector one feature short: onnxruntime rejects it, so the smoke test throws
    ((ObjectNode) edited.withArray("golden_vectors").get(0)).withArray("features").remove(0);
    byte[] bad = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("smoke_test"));
    assertThat(refused("smoke_test")).isEqualTo(1);
  }

  /** Served under another name or version, its decisions would name the wrong model. */
  @Test
  void aModelWhoseOwnMetadataNamesAnotherModelOrVersionIsRefused() throws Exception {
    ObjectNode version = (ObjectNode) JSON.readTree(metaJson);
    version.put("version", 2);
    ObjectNode name = (ObjectNode) JSON.readTree(metaJson);
    name.put("model_name", "credit_default");
    for (ObjectNode edited : List.of(version, name)) {
      byte[] bad = JSON.writeValueAsBytes(edited);
      assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
          .isInstanceOfSatisfying(
              ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("meta"));
    }
    assertThat(refused("meta")).isEqualTo(2);
  }

  /** NaN is neither above nor below a limit, and a model that scores NaN holds no payment. */
  @ParameterizedTest
  @ValueSource(strings = {"raw", "calibrated"})
  void aNanInTheGoldenCheckIsRefusedBySmokeTest(String field) throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    ((ObjectNode) edited.withArray("golden_vectors").get(0)).put(field, Double.NaN);
    byte[] bad = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", bad), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("smoke_test"));
  }

  /** The file itself scores NaN: its trees' base score is NaN, and the metadata is right. */
  @Test
  void aModelThatScoresNanIsRefusedBySmokeTest() throws Exception {
    String field = "base_values=";
    int at = new String(onnx, ISO_8859_1).indexOf(field) + field.length();
    ByteBuffer.wrap(onnx).order(ByteOrder.LITTLE_ENDIAN).putFloat(at, Float.NaN);
    sha = sha256(onnx);
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    edited.put("onnx_sha256", sha);
    byte[] json = JSON.writeValueAsBytes(edited);
    assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", json), onnx))
        .isInstanceOfSatisfying(
            ModelRefusedException.class, e -> assertThat(e.reason()).isEqualTo("smoke_test"))
        .hasMessageContaining("raw NaN");
  }

  @ParameterizedTest
  @ValueSource(booleans = {true, false})
  void aRefusedModelsSessionIsClosed(boolean smokeTestThrows) {
    AtomicReference<LoadedModel> refused = new AtomicReference<>();
    try (var smokeTest = mockStatic(GoldenSmokeTest.class)) {
      smokeTest
          .when(() -> GoldenSmokeTest.run(any()))
          .thenAnswer(call -> {
            refused.set(call.getArgument(0));
            if (smokeTestThrows) {
              throw new IllegalStateException("scoring failed");
            }
            return List.of("golden 1 raw 0.1 against 0.2");
          });
      assertThatThrownBy(() -> verifier.verify(deployment(), meta("DEPLOYED", metaJson), onnx))
          .isInstanceOf(ModelRefusedException.class);
    }
    assertThat(refused.get().isClosed()).isTrue();
  }

  @ParameterizedTest
  @ValueSource(strings = {"status", "sha256", "meta", "smoke_test"})
  void aRefusalLogsExactlyOneWarnLine(String reason) throws Exception {
    ObjectNode edited = (ObjectNode) JSON.readTree(metaJson);
    if (reason.equals("smoke_test")) {
      ((ObjectNode) edited.withArray("golden_vectors").get(0)).put("raw", 2.0);
    } else if (reason.equals("meta")) {
      edited.remove("t_hold");
    }
    String status = reason.equals("status") ? "SUBMITTED" : "DEPLOYED";
    byte[] bytes = reason.equals("sha256") ? new byte[] {1} : onnx;
    VersionMeta bad = meta(status, JSON.writeValueAsBytes(edited));
    assertThatThrownBy(() -> verifier.verify(deployment(), bad, bytes))
        .isInstanceOf(ModelRefusedException.class);
    assertThat(logs.list).hasSize(1);
    assertThat(logs.list.get(0).getLevel()).isEqualTo(Level.WARN);
    assertThat(logs.list.get(0).getFormattedMessage())
        .startsWith("refused fraud_gbm v1: " + reason + ": ");
  }
}
