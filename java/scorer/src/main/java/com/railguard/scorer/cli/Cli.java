package com.railguard.scorer.cli;

import com.railguard.scorer.decision.DecisionPolicy;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureVector;
import com.railguard.scorer.model.GoldenSmokeTest;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelLoadException;
import com.railguard.scorer.model.ModelMeta;
import com.railguard.scorer.model.ReasonCodes;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * The jar's command-line modes, run without Spring (spec 9.8):
 *
 * <p>{@code parity --model <onnx> --meta <json> (--golden | --fixture <jsonl> [--expected <jsonl>])
 * [--out <jsonl>]} scores every vector and writes {uetr, raw, calibrated, model_outcome, reasons}.
 * The reasons are the model's own (spec 9.5, no rule codes), which EXPL-002 compares with SHAP.
 * Where an expected raw score is known it must be within 1e-5 (PAR-002), and with --golden each
 * golden calibrated score must pass GoldenSmokeTest's calibration check, or the exit code is 1.
 *
 * <p>{@code bench --model <onnx> --meta <json> --vectors N [--seed S]} times N in-process scorings
 * (raw score and calibration) after 10,000 warm-up calls and prints p50, p99 and max (OPS-001).
 *
 * <p>Exit codes: 0 success, 1 parity failure or a model that can't load, 2 bad arguments.
 */
public final class Cli {

  public static final Set<String> COMMANDS = Set.of("parity", "bench");
  static final double PAR_002 = 1e-5;
  static final int WARM_UP = 10_000;
  private static final JsonMapper JSON = JsonMapper.builder().build();

  private Cli() {}

  public static int run(String[] args) {
    try {
      if (args.length == 0 || !COMMANDS.contains(args[0])) {
        throw new IllegalArgumentException("usage: parity|bench --model <onnx> --meta <json> ...");
      }
      Map<String, String> options = options(Arrays.copyOfRange(args, 1, args.length));
      FeatureSpec spec = FeatureSpec.load();
      boolean parity = args[0].equals("parity");
      LoadedModel model =
          LoadedModel.load(
              Path.of(required(options, "--model")),
              Path.of(required(options, "--meta")),
              spec,
              !parity); // parity is the golden check, so it reports a mismatch (exit 1, summary)
      try (model) {
        return parity ? parity(model, spec, options) : bench(model, options);
      }
    } catch (IllegalArgumentException e) {
      System.err.println(e.getMessage());
      return 2;
    } catch (ModelLoadException | IOException e) {
      System.err.println(e.getMessage());
      return 1;
    }
  }

  private static Map<String, String> options(String[] args) {
    Map<String, String> out = new HashMap<>();
    for (int i = 0; i < args.length; i++) {
      if (!args[i].startsWith("--")) {
        throw new IllegalArgumentException("unexpected argument " + args[i]);
      }
      boolean flag = i + 1 >= args.length || args[i + 1].startsWith("--");
      out.put(args[i], flag ? "" : args[++i]);
    }
    return out;
  }

  private static String required(Map<String, String> options, String name) {
    String value = options.get(name);
    if (value == null || value.isEmpty()) {
      throw new IllegalArgumentException(name + " is required");
    }
    return value;
  }

  private record Row(String uetr, List<Double> features, Double raw, Double calibrated) {}

  private static int parity(LoadedModel model, FeatureSpec spec, Map<String, String> options)
      throws IOException {
    List<Row> rows = new ArrayList<>();
    boolean golden = options.containsKey("--golden");
    if (golden) {
      for (ModelMeta.Golden g : model.meta().goldenVectors()) {
        rows.add(new Row(g.uetr(), g.features(), g.raw(), g.calibrated()));
      }
    } else {
      Map<String, JsonNode> expected = new HashMap<>();
      if (options.containsKey("--expected")) {
        for (String line : Files.readAllLines(Path.of(required(options, "--expected")))) {
          JsonNode e = JSON.readTree(line);
          expected.put(e.get("uetr").asString(), e);
        }
      }
      for (String line : Files.readAllLines(Path.of(required(options, "--fixture")))) {
        JsonNode r = JSON.readTree(line);
        JsonNode e = expected.getOrDefault(r.get("uetr").asString(), r);
        List<Double> features = new ArrayList<>();
        r.get("features").values().forEach(v -> features.add(v.asDouble()));
        rows.add(
            new Row(
                r.get("uetr").asString(),
                features,
                e.has("raw") ? e.get("raw").asDouble() : null,
                e.has("calibrated") ? e.get("calibrated").asDouble() : null));
      }
    }
    double maxRaw = 0;
    double maxCalibrated = 0;
    int failures = 0;
    List<String> lines = new ArrayList<>(rows.size());
    for (Row row : rows) {
      double raw = model.raw(modelInput(row.features(), spec, model.spec()));
      double calibrated = model.calibrated(raw);
      boolean failed = false;
      if (row.raw() != null) {
        double diff = Math.abs(raw - row.raw());
        maxRaw = Math.max(maxRaw, diff);
        failed = diff > PAR_002;
      }
      if (row.calibrated() != null) {
        maxCalibrated = Math.max(maxCalibrated, Math.abs(calibrated - row.calibrated()));
      }
      // The smoke test's calibration check, skipped at load, so the verdict is a load's (M5 R15).
      if (golden && GoldenSmokeTest.calibrationDisagrees(model, row.raw(), row.calibrated())) {
        failed = true;
      }
      failures += failed ? 1 : 0;
      Map<String, Object> line = new LinkedHashMap<>();
      line.put("uetr", row.uetr());
      line.put("raw", raw);
      line.put("calibrated", calibrated);
      line.put(
          "model_outcome",
          DecisionPolicy.modelOutcome(calibrated, model.meta().tHold(), model.meta().tBlock())
              .name());
      FeatureVector vector =
          new FeatureVector(
              spec, row.features().stream().mapToDouble(Double::doubleValue).toArray());
      line.put(
          "reasons", ReasonCodes.from(List.of(), vector, model.meta().reasonReference(), spec));
      lines.add(JSON.writeValueAsString(line));
    }
    String out = options.get("--out");
    if (out == null) {
      lines.forEach(System.out::println);
    } else {
      Files.write(Path.of(out), lines, StandardCharsets.UTF_8);
    }
    Map<String, Object> summary = new LinkedHashMap<>();
    summary.put("rows", rows.size());
    summary.put("max_raw_diff", maxRaw);
    summary.put("max_calibrated_diff", maxCalibrated);
    summary.put("failures", failures);
    System.err.println(JSON.writeValueAsString(summary));
    return failures == 0 ? 0 : 1;
  }

  private static int bench(LoadedModel model, Map<String, String> options) {
    int n;
    long seed;
    try {
      n = Integer.parseInt(required(options, "--vectors"));
      seed = Long.parseLong(options.getOrDefault("--seed", "7"));
    } catch (NumberFormatException e) {
      throw new IllegalArgumentException("--vectors and --seed take whole numbers", e);
    }
    Random random = new Random(seed);
    List<ModelMeta.Golden> golden = model.meta().goldenVectors();
    List<ModelMeta.ReasonRef> refs = model.meta().reasonReference();
    float[][] vectors = new float[n][];
    for (int i = 0; i < n; i++) {
      List<Double> base = golden.get(random.nextInt(golden.size())).features();
      float[] v = floats(base);
      for (int j = 0; j < v.length; j++) {
        ModelMeta.ReasonRef ref = refs.get(j);
        if (random.nextBoolean() && ref.p01() != null && ref.p99() != null) {
          v[j] = (float) (ref.p01() + random.nextDouble() * (ref.p99() - ref.p01()));
        }
      }
      vectors[i] = v;
    }
    double sink = 0;
    for (int i = 0; i < WARM_UP; i++) {
      sink += model.calibrated(model.raw(vectors[i % n]));
    }
    long[] nanos = new long[n];
    for (int i = 0; i < n; i++) {
      long started = System.nanoTime();
      sink += model.calibrated(model.raw(vectors[i]));
      nanos[i] = System.nanoTime() - started;
    }
    Arrays.sort(nanos);
    Map<String, Object> result = new LinkedHashMap<>();
    result.put("vectors", n);
    result.put("warm_up", WARM_UP);
    result.put("p50_ms", nanos[n / 2] / 1e6);
    result.put("p99_ms", nanos[(int) Math.ceil(n * 0.99) - 1] / 1e6);
    result.put("max_ms", nanos[n - 1] / 1e6);
    result.put("checksum", sink); // keeps the scoring calls from being optimised away
    System.out.println(JSON.writeValueAsString(result));
    return 0;
  }

  /**
   * A fixture row (a v1 vector, as export-fixture writes it) as the model's own spec sees it
   * (ADR-014). Golden vectors are already model inputs; min() leaves them as they are.
   */
  static float[] modelInput(List<Double> row, FeatureSpec v1, FeatureSpec target) {
    double[] values = new double[row.size()];
    for (int i = 0; i < values.length; i++) {
      values[i] = row.get(i);
    }
    return new FeatureVector(v1, values).forSpec(target).asFloats();
  }

  private static float[] floats(List<Double> values) {
    float[] out = new float[values.size()];
    for (int i = 0; i < out.length; i++) {
      out[i] = values.get(i).floatValue();
    }
    return out;
  }
}
