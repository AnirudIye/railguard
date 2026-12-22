package com.railguard.scorer.cli;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelMeta;
import com.railguard.scorer.model.ReasonCodes;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** scorer.jar parity and bench (spec 9.8): PAR-002 and OPS-001 run without the web server. */
class CliTest {

  static final JsonMapper JSON = JsonMapper.builder().build();
  static final String MODEL = "build/test-model/model.onnx";
  static final String META = "build/test-model/model_meta.json";
  @TempDir Path tmp;

  @Test
  void parityOnTheGoldenVectorsWritesEveryScoreAndPasses() throws Exception {
    Path out = tmp.resolve("scores.jsonl");
    int code =
        Cli.run(
            new String[] {
              "parity", "--model", MODEL, "--meta", META, "--golden", "--out", out.toString()
            });
    assertThat(code).isZero();
    List<String> lines = Files.readAllLines(out);
    assertThat(lines).hasSize(100);
    JsonNode first = JSON.readTree(lines.get(0));
    assertThat(
            first.has("uetr")
                && first.has("raw")
                && first.has("calibrated")
                && first.has("model_outcome"))
        .isTrue();
  }

  @Test
  void parityLinesCarryModelReasons() throws Exception {
    Path out = tmp.resolve("scores.jsonl");
    assertThat(
            Cli.run(
                new String[] {
                  "parity", "--model", MODEL, "--meta", META, "--golden", "--out", out.toString()
                }))
        .isZero();
    FeatureSpec spec = FeatureSpec.load();
    ModelMeta meta = JSON.readValue(Files.readString(Path.of(META)), ModelMeta.class);
    Set<String> enumCodes = new HashSet<>();
    try (InputStream in =
        CliTest.class.getResourceAsStream("/contracts/schemas/decision.v1.schema.json")) {
      JSON.readTree(in)
          .at("/properties/reasons/items/enum")
          .values()
          .forEach(c -> enumCodes.add(c.asString()));
    }
    assertThat(enumCodes).contains("AMOUNT_HIGH");
    List<String> lines = Files.readAllLines(out);
    int withReasons = 0;
    try (LoadedModel model = LoadedModel.load(Path.of(MODEL), Path.of(META), spec)) {
      for (int i = 0; i < lines.size(); i++) {
        JsonNode line = JSON.readTree(lines.get(i));
        ModelMeta.Golden golden = meta.goldenVectors().get(i);
        assertThat(line.get("uetr").asString()).isEqualTo(golden.uetr());
        List<String> reasons = new ArrayList<>();
        line.get("reasons").values().forEach(r -> reasons.add(r.asString()));
        assertThat(reasons)
            .hasSizeLessThanOrEqualTo(3)
            .isSubsetOf(enumCodes)
            .isEqualTo(ReasonCodes.ofModel(Cli.modelInput(golden.features(), spec, spec), model));
        withReasons += reasons.isEmpty() ? 0 : 1;
      }
    }
    assertThat(withReasons).isPositive(); // something raised the top-scored golden vectors
  }

  @Test
  void parityFailsAScoreThatCantBeCompared() throws Exception {
    ObjectNode meta = (ObjectNode) JSON.readTree(Files.readString(Path.of(META)));
    ((ObjectNode) meta.get("golden_vectors").get(0)).put("raw", Double.NaN);
    Path nan = tmp.resolve("model_meta.json");
    Files.writeString(nan, JSON.writeValueAsString(meta));
    String out = tmp.resolve("o.jsonl").toString();
    String[] args = {
      "parity", "--model", MODEL, "--meta", nan.toString(), "--golden", "--out", out
    };
    assertThat(Cli.run(args)).isEqualTo(1);
  }

  /**
   * parity skips the load-time golden smoke test but reaches its verdict: a golden raw score off by
   * more than 1e-5, or a golden calibrated score the table doesn't reproduce within 1e-12, is a
   * failure (exit 1, with the summary), and every other load refuses the same model (M5 R13, R15).
   */
  @ParameterizedTest
  @ValueSource(strings = {"raw", "calibrated"})
  void parityReportsAGoldenMismatchThatOtherLoadsRefuse(String field) throws Exception {
    ObjectNode meta = (ObjectNode) JSON.readTree(Files.readString(Path.of(META)));
    ObjectNode first = (ObjectNode) meta.get("golden_vectors").get(0);
    first.put(field, first.get(field).asDouble() + 0.01);
    Path perturbed = tmp.resolve("model_meta.json");
    Files.writeString(perturbed, JSON.writeValueAsString(meta));
    PrintStream original = System.err;
    ByteArrayOutputStream captured = new ByteArrayOutputStream();
    System.setErr(new PrintStream(captured, true, StandardCharsets.UTF_8));
    int code;
    try {
      code =
          Cli.run(
              new String[] {
                "parity",
                "--model",
                MODEL,
                "--meta",
                perturbed.toString(),
                "--golden",
                "--out",
                tmp.resolve("o.jsonl").toString()
              });
    } finally {
      System.setErr(original);
    }
    assertThat(code).isEqualTo(1);
    List<String> stderr = captured.toString(StandardCharsets.UTF_8).strip().lines().toList();
    JsonNode summary = JSON.readTree(stderr.get(stderr.size() - 1));
    assertThat(summary.get("rows").asInt()).isEqualTo(100);
    assertThat(summary.get("failures").asInt()).isEqualTo(1);
    assertThat(summary.get("max_" + field + "_diff").asDouble()).isCloseTo(0.01, within(1e-6));
    assertThat(
            Cli.run(
                new String[] {
                  "bench", "--model", MODEL, "--meta", perturbed.toString(), "--vectors", "10"
                }))
        .isEqualTo(1);
  }

  @Test
  void parityGivesAV2ModelAFixtureRowWithCappedAges() {
    FeatureSpec v1 = FeatureSpec.load();
    List<Double> row = new ArrayList<>(java.util.Collections.nCopies(FeatureSpec.SIZE, 30.0));
    float[] v2 = Cli.modelInput(row, v1, FeatureSpec.load("v2")).asFloats();
    assertThat(v2[v1.index("dbt_age_days")]).isEqualTo(14.0f);
    assertThat(v2[v1.index("cdt_age_days")]).isEqualTo(14.0f);
    assertThat(v2[v1.index("amount_log")]).isEqualTo(30.0f);
    assertThat(Cli.modelInput(row, v1, v1).get("dbt_age_days")).isEqualTo(30.0);
  }

  @Test
  void aFixtureWithAWrongExpectedScoreFails() throws Exception {
    JsonNode meta = JSON.readTree(Files.readString(Path.of(META)));
    ObjectNode row = (ObjectNode) meta.get("golden_vectors").get(0).deepCopy();
    row.put("raw", row.get("raw").asDouble() + 0.01);
    Path fixture = tmp.resolve("fixture.jsonl");
    Files.writeString(fixture, JSON.writeValueAsString(row) + "\n");
    int code =
        Cli.run(
            new String[] {
              "parity",
              "--model",
              MODEL,
              "--meta",
              META,
              "--fixture",
              fixture.toString(),
              "--out",
              tmp.resolve("o.jsonl").toString()
            });
    assertThat(code).isEqualTo(1);
  }

  @Test
  void benchPrintsLatencyPercentiles() throws Exception {
    PrintStream original = System.out;
    ByteArrayOutputStream captured = new ByteArrayOutputStream();
    System.setOut(new PrintStream(captured, true, StandardCharsets.UTF_8));
    int code;
    try {
      code =
          Cli.run(new String[] {"bench", "--model", MODEL, "--meta", META, "--vectors", "20000"});
    } finally {
      System.setOut(original);
    }
    assertThat(code).isZero();
    JsonNode result = JSON.readTree(captured.toString(StandardCharsets.UTF_8).strip());
    assertThat(result.get("vectors").asInt()).isEqualTo(20_000);
    assertThat(result.get("p50_ms").asDouble()).isPositive();
    assertThat(result.get("p99_ms").asDouble())
        .isGreaterThanOrEqualTo(result.get("p50_ms").asDouble());
    assertThat(result.get("max_ms").asDouble())
        .isGreaterThanOrEqualTo(result.get("p99_ms").asDouble());
  }

  @Test
  void badArgumentsExitWithTwo() {
    assertThat(Cli.run(new String[] {"parity", "--model"})).isEqualTo(2);
    assertThat(Cli.run(new String[] {"bench", "--vectors", "x", "--model", MODEL, "--meta", META}))
        .isEqualTo(2);
    assertThat(Cli.run(new String[] {"nope"})).isEqualTo(2);
  }
}
