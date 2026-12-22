package com.railguard.scorer.model;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtException;
import ai.onnxruntime.OrtSession;
import com.railguard.scorer.features.FeatureSpec;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.json.JsonMapper;

/**
 * One servable model (spec 9.4): its onnxruntime session, calibration table, thresholds and reason
 * reference. load checks the folder before anything is served: the ONNX file's hash, the feature
 * names, the required metadata, and every golden vector (GoldenSmokeTest).
 */
public final class LoadedModel implements AutoCloseable {

  private static final JsonMapper JSON = JsonMapper.builder().build();

  private final OrtEnvironment env;
  private final OrtSession session;
  private final ModelMeta meta;
  private final FeatureSpec spec;
  private final Calibration calibration;
  private volatile boolean closed;

  private LoadedModel(OrtEnvironment env, OrtSession session, ModelMeta meta, FeatureSpec spec) {
    this.env = env;
    this.session = session;
    this.meta = meta;
    this.spec = spec;
    this.calibration =
        new Calibration(meta.calibration().thresholds(), meta.calibration().values());
  }

  public static LoadedModel load(Path dir, FeatureSpec spec) throws ModelLoadException {
    return load(dir.resolve("model.onnx"), dir.resolve("model_meta.json"), spec);
  }

  public static LoadedModel load(Path onnx, Path metaFile, FeatureSpec spec)
      throws ModelLoadException {
    return load(onnx, metaFile, spec, true);
  }

  /**
   * As above; {@code goldenSmokeTest} false skips only the golden vectors, for {@code scorer.jar
   * parity}, which is that check itself and must report its numbers rather than refuse (M5 R13).
   */
  public static LoadedModel load(
      Path onnx, Path metaFile, FeatureSpec spec, boolean goldenSmokeTest)
      throws ModelLoadException {
    Path dir = onnx.getParent();
    if (!Files.isRegularFile(onnx) || !Files.isRegularFile(metaFile)) {
      throw new ModelLoadException(dir + " needs model.onnx and model_meta.json");
    }
    try {
      return load(
          Files.readAllBytes(onnx),
          Files.readAllBytes(metaFile),
          spec,
          goldenSmokeTest,
          dir.toString());
    } catch (IOException e) {
      throw new ModelLoadException("can't load " + dir + ": " + e.getMessage(), e);
    }
  }

  /** As the path overload, from bytes already in memory (the registry's download). */
  public static LoadedModel load(byte[] onnx, byte[] metaJson, FeatureSpec spec)
      throws ModelLoadException {
    return load(onnx, metaJson, spec, true);
  }

  /** As above; false skips only the golden vectors, for a caller that runs them itself. */
  public static LoadedModel load(
      byte[] onnx, byte[] metaJson, FeatureSpec spec, boolean goldenSmokeTest)
      throws ModelLoadException {
    return load(onnx, metaJson, spec, goldenSmokeTest, "model");
  }

  private static LoadedModel load(
      byte[] bytes, byte[] metaJson, FeatureSpec spec, boolean goldenSmokeTest, String what)
      throws ModelLoadException {
    try {
      ModelMeta meta = JSON.readValue(metaJson, ModelMeta.class);
      FeatureSpec own = ownSpec(meta, spec);
      check(meta, bytes, own);
      OrtEnvironment env = OrtEnvironment.getEnvironment();
      try (OrtSession.SessionOptions options = new OrtSession.SessionOptions()) {
        // One thread: onnxruntime sums trees in a different order across threads (M4 Task 2).
        options.setIntraOpNumThreads(1);
        options.setInterOpNumThreads(1);
        LoadedModel model = new LoadedModel(env, env.createSession(bytes, options), meta, own);
        List<String> failures = goldenSmokeTest ? GoldenSmokeTest.run(model) : List.of();
        if (!failures.isEmpty()) {
          model.close();
          throw new ModelLoadException(
              "golden vectors disagree: "
                  + String.join("; ", failures.subList(0, Math.min(3, failures.size()))));
        }
        return model;
      }
    } catch (JacksonException | OrtException e) {
      throw new ModelLoadException("can't load " + what + ": " + e.getMessage(), e);
    }
  }

  /**
   * The spec of the model's feature_spec_version (ADR-014): scorer's own (v1) when the meta names
   * it or names none, else that version's file. A version the scorer can't find is refused.
   */
  private static FeatureSpec ownSpec(ModelMeta meta, FeatureSpec scorer) throws ModelLoadException {
    String version = meta.featureSpecVersion();
    if (version == null || version.equals(scorer.version())) {
      return scorer;
    }
    try {
      return FeatureSpec.load(version);
    } catch (IllegalArgumentException e) {
      throw new ModelLoadException("unknown feature_spec_version " + version, e);
    }
  }

  private static void check(ModelMeta meta, byte[] onnx, FeatureSpec spec)
      throws ModelLoadException {
    if (meta.modelName() == null
        || meta.version() == null
        || meta.calibration() == null
        || meta.tHold() == null
        || meta.reasonReference() == null
        || meta.onnxSha256() == null
        || meta.goldenVectors() == null
        || meta.goldenVectors().isEmpty()) {
      throw new ModelLoadException(
          "model_meta.json lacks one of model_name, version, calibration, t_hold, reason_reference,"
              + " onnx_sha256 or golden_vectors");
    }
    if (!spec.names().equals(meta.featureNames())) {
      throw new ModelLoadException(
          "feature_names don't match features." + spec.version() + ".yaml");
    }
    if (!spec.names()
        .equals(meta.reasonReference().stream().map(ModelMeta.ReasonRef::name).toList())) {
      throw new ModelLoadException(
          "reason_reference doesn't match features." + spec.version() + ".yaml");
    }
    if (!sha256(onnx).equals(meta.onnxSha256())) {
      throw new ModelLoadException("model.onnx doesn't match its onnx_sha256");
    }
  }

  private static String sha256(byte[] bytes) {
    try {
      return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    } catch (NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }

  /** The model's fraud probability for one float32 feature vector. */
  public double raw(float[] features) {
    return raw(new float[][] {features})[0];
  }

  /** As above for several vectors; on one thread a score doesn't depend on its batch. */
  public double[] raw(float[][] rows) {
    try (OnnxTensor tensor = OnnxTensor.createTensor(env, rows);
        OrtSession.Result result = session.run(Map.of("features", tensor))) {
      float[][] probabilities = (float[][]) result.get("probabilities").orElseThrow().getValue();
      return Arrays.stream(probabilities).mapToDouble(p -> p[1]).toArray();
    } catch (OrtException e) {
      throw new IllegalStateException("scoring failed", e);
    }
  }

  public double calibrated(double raw) {
    return calibration.apply(raw);
  }

  public Calibration calibration() {
    return calibration;
  }

  public ModelMeta meta() {
    return meta;
  }

  /** The feature spec this model scores on (its feature_spec_version; v1 if none). */
  public FeatureSpec spec() {
    return spec;
  }

  public boolean isClosed() {
    return closed;
  }

  @Override
  public void close() {
    if (!closed) {
      closed = true;
      try {
        session.close();
      } catch (OrtException e) {
        throw new IllegalStateException(e);
      }
    }
  }
}
