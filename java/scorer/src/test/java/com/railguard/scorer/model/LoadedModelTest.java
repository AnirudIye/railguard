package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.railguard.scorer.features.FeatureSpec;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** Loading a model folder, and every way it can be refused (M4 plan D5, Review Focus 5). */
class LoadedModelTest {

  static final Path TEST_MODEL = Path.of("build/test-model");
  static final FeatureSpec SPEC = FeatureSpec.load();
  static final JsonMapper JSON = JsonMapper.builder().build();
  @TempDir Path tmp;

  private Path copy() throws IOException {
    for (String f : new String[] {"model.onnx", "model_meta.json"}) {
      Files.copy(TEST_MODEL.resolve(f), tmp.resolve(f));
    }
    return tmp;
  }

  private void editMeta(Path dir, java.util.function.Consumer<ObjectNode> edit) throws IOException {
    ObjectNode meta = (ObjectNode) JSON.readTree(Files.readString(dir.resolve("model_meta.json")));
    edit.accept(meta);
    Files.writeString(dir.resolve("model_meta.json"), JSON.writeValueAsString(meta));
  }

  @Test
  void theTestModelLoadsAndPassesItsGoldenVectors() throws Exception {
    try (LoadedModel model = LoadedModel.load(TEST_MODEL, SPEC)) {
      assertThat(model.meta().modelName()).isEqualTo("fraud_gbm");
      assertThat(model.meta().version()).isEqualTo(1);
      assertThat(GoldenSmokeTest.run(model)).isEmpty();
      ModelMeta.Golden g = model.meta().goldenVectors().get(0);
      float[] x = new float[25];
      for (int i = 0; i < 25; i++) {
        x[i] = g.features().get(i).floatValue();
      }
      assertThat(model.raw(x)).isEqualTo(g.raw()); // one thread, one row: bit for bit
    }
  }

  @Test
  void aModelServesItsOwnFeatureSpec() throws Exception {
    try (LoadedModel v1 = LoadedModel.load(TEST_MODEL, SPEC)) {
      assertThat(v1.spec().version()).isEqualTo("v1");
    }
    Path dir = copy();
    editMeta(dir, m -> m.put("feature_spec_version", "v2"));
    try (LoadedModel v2 = LoadedModel.load(dir, SPEC)) {
      assertThat(v2.spec().version()).isEqualTo("v2"); // golden vectors are model inputs: they pass
    }
    editMeta(dir, m -> m.remove("feature_spec_version"));
    try (LoadedModel old = LoadedModel.load(dir, SPEC)) {
      assertThat(old.spec().version()).isEqualTo("v1"); // a meta without one means v1
    }
  }

  @Test
  void anUnknownFeatureSpecVersionIsRefused() throws Exception {
    Path dir = copy();
    editMeta(dir, m -> m.put("feature_spec_version", "v9"));
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC))
        .isInstanceOf(ModelLoadException.class)
        .hasMessageContaining("unknown feature_spec_version v9");
  }

  @Test
  void aMissingFolderIsRefused() {
    assertThatThrownBy(() -> LoadedModel.load(tmp.resolve("nope"), SPEC))
        .isInstanceOf(ModelLoadException.class)
        .hasMessageContaining("model.onnx");
  }

  @Test
  void aChangedModelFileFailsTheHashCheck() throws Exception {
    Path dir = copy();
    Files.write(dir.resolve("model.onnx"), new byte[] {1}, java.nio.file.StandardOpenOption.APPEND);
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC))
        .isInstanceOf(ModelLoadException.class)
        .hasMessageContaining("onnx_sha256");
  }

  @Test
  void metadataWithoutTHoldIsRefused() throws Exception {
    Path dir = copy();
    editMeta(dir, m -> m.remove("t_hold"));
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC)).hasMessageContaining("t_hold");
  }

  @Test
  void featureNamesOutOfStepWithTheSpecAreRefused() throws Exception {
    Path dir = copy();
    editMeta(dir, m -> m.withArray("feature_names").set(0, "something_else"));
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC)).hasMessageContaining("feature_names");
  }

  @Test
  void aReasonReferenceOutOfStepWithTheSpecIsRefused() throws Exception {
    Path dir = copy();
    editMeta(dir, m -> m.withArray("reason_reference").remove(24));
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC)).hasMessageContaining("reason_reference");
  }

  @Test
  void aBatchScoresLikeOnePaymentAtATime() throws Exception {
    try (LoadedModel model = LoadedModel.load(TEST_MODEL, SPEC)) {
      float[][] rows = new float[60][25];
      java.util.Random random = new java.util.Random(7);
      for (float[] row : rows) {
        for (int i = 0; i < row.length; i++) {
          row[i] = (float) random.nextGaussian();
        }
      }
      double[] batch = model.raw(rows);
      for (int i = 0; i < rows.length; i++) {
        assertThat(batch[i]).isEqualTo(model.raw(rows[i]));
      }
    }
  }

  @Test
  void aGoldenVectorThatDisagreesFailsTheSmokeTest() throws Exception {
    Path dir = copy();
    editMeta(dir, m -> ((ObjectNode) m.withArray("golden_vectors").get(3)).put("raw", 0.123456));
    assertThatThrownBy(() -> LoadedModel.load(dir, SPEC))
        .isInstanceOf(ModelLoadException.class)
        .hasMessageContaining("golden");
  }
}
