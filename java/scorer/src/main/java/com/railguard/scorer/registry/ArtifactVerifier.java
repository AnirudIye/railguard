package com.railguard.scorer.registry;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.GoldenSmokeTest;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelLoadException;
import com.railguard.scorer.model.ModelMeta;
import io.micrometer.core.instrument.MeterRegistry;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * The scorer's last line of the approval gate (spec 4.3 step 5; plan D3: registry-api passes bytes
 * through unverified). Refuses, in this order: a status other than APPROVED or DEPLOYED, a sha256
 * that isn't the inventory's, metadata that won't load, doesn't match the bytes or is another
 * version's, and golden vectors the model gets wrong.
 */
// Not final: ModelSyncTest records the models it returns.
public class ArtifactVerifier {

  private static final Logger LOG = LoggerFactory.getLogger(ArtifactVerifier.class);

  private final FeatureSpec spec;
  private final MeterRegistry meters;

  public ArtifactVerifier(FeatureSpec spec, MeterRegistry meters) {
    this.spec = spec;
    this.meters = meters;
    // Every reason at 0 from the start: rate() never counts a series' first sample.
    for (String reason : new String[] {"status", "sha256", "meta", "smoke_test"}) {
      meters.counter("railguard_model_refused_total", "reason", reason);
    }
  }

  public LoadedModel verify(Deployment d, VersionMeta m, byte[] onnx) throws ModelRefusedException {
    if (!"APPROVED".equals(m.status()) && !"DEPLOYED".equals(m.status())) {
      throw refuse(d, "status", "status is " + m.status());
    }
    String actual = sha256(onnx);
    if (!actual.equals(d.artifactSha256()) || !actual.equals(m.artifactSha256())) {
      throw refuse(
          d,
          "sha256",
          "artifact hashes to "
              + actual
              + ", inventory says "
              + d.artifactSha256()
              + " and "
              + m.artifactSha256());
    }
    LoadedModel model;
    try {
      model = LoadedModel.load(onnx, m.metaJson(), spec, false);
    } catch (ModelLoadException e) {
      throw refuse(d, "meta", e.getMessage());
    }
    try {
      check(d, model);
    } catch (ModelRefusedException e) {
      model.close();
      throw e;
    }
    return model;
  }

  private void check(Deployment d, LoadedModel model) throws ModelRefusedException {
    ModelMeta meta = model.meta();
    if (!d.modelName().equals(meta.modelName()) || d.version() != meta.version()) {
      throw refuse(d, "meta", "model_meta.json is for " + meta.modelName() + " v" + meta.version());
    }
    List<String> failures;
    try {
      failures = GoldenSmokeTest.run(model);
    } catch (RuntimeException e) {
      throw refuse(d, "smoke_test", "the golden vectors can't be run: " + e.getMessage());
    }
    if (!failures.isEmpty()) {
      throw refuse(
          d, "smoke_test", String.join("; ", failures.subList(0, Math.min(3, failures.size()))));
    }
  }

  private ModelRefusedException refuse(Deployment d, String reason, String detail) {
    meters.counter("railguard_model_refused_total", "reason", reason).increment();
    LOG.warn("refused {} v{}: {}: {}", d.modelName(), d.version(), reason, detail);
    return new ModelRefusedException(reason, detail);
  }

  private static String sha256(byte[] bytes) {
    try {
      return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    } catch (NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }
}
