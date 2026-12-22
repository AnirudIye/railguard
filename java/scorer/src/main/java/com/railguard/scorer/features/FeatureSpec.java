package com.railguard.scorer.features;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.time.ZoneId;
import java.util.Arrays;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;
import tools.jackson.dataformat.yaml.YAMLMapper;

/**
 * A feature spec, contracts/features/features.vN.yaml (spec 8.1): the 25 names in index order, the
 * window lengths, the timezone, the remittance keywords, each feature's sentinel (missing_value),
 * if any, and each feature's cap, if any; and the reason-code table, reason-codes.v1.yaml (spec
 * 9.5), which is the same for every version. Python reads the same files. The scorer computes v1; a
 * later version's vector is v1's with min(value, cap) on each capped feature (ADR-014).
 */
public record FeatureSpec(
    String version,
    ZoneId zone,
    List<String> names,
    Map<String, Long> windowsMs,
    Set<String> remitKeywords,
    Map<String, Double> missingValues,
    Map<String, Double> caps,
    Map<String, ReasonRule> reasonRules) {

  public static final int SIZE = 25;
  private static final String FOLDER = "/contracts/features/";
  private static final YAMLMapper YAML = YAMLMapper.builder().build();

  /** What one feature's value may be called; the table's own comments define each field. */
  @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
  public record ReasonRule(
      String above, String below, String missing, Double atLeast, Double atMost) {

    /** The code that is true of value, if any. */
    public Optional<String> code(double value, double median, Double missingValue) {
      if (missingValue != null && value == missingValue) {
        return Optional.ofNullable(missing);
      }
      if (value > median && (atLeast == null || value >= atLeast)) {
        return Optional.ofNullable(above);
      }
      if (value < median && (atMost == null || value <= atMost)) {
        return Optional.ofNullable(below);
      }
      return Optional.empty();
    }
  }

  private record ReasonTable(String version, Map<String, ReasonRule> features) {}

  /** features.v1.yaml, the vector the scorer computes and the rules read. */
  public static FeatureSpec load() {
    return load("v1");
  }

  /** features.{version}.yaml; IllegalArgumentException if the classpath has no such file. */
  public static FeatureSpec load(String version) {
    String file = "features." + version + ".yaml";
    try (InputStream in = FeatureSpec.class.getResourceAsStream(FOLDER + file)) {
      if (in == null) {
        throw new IllegalArgumentException(file + " is missing from the classpath");
      }
      JsonNode root = YAML.readTree(in);
      String[] names = new String[root.get("features").size()];
      Map<String, Double> missing = new LinkedHashMap<>();
      Map<String, Double> caps = new LinkedHashMap<>();
      for (JsonNode f : root.get("features").values()) {
        if (f.has("cap") && !f.get("cap").isNull()) {
          caps.put(f.get("name").asString(), f.get("cap").asDouble());
        }
        names[f.get("index").asInt()] = f.get("name").asString();
        if (!f.get("missing_value").isNull()) {
          missing.put(f.get("name").asString(), f.get("missing_value").asDouble());
        }
      }
      if (names.length != SIZE || Arrays.asList(names).contains(null)) {
        throw new IllegalStateException(file + " needs indexes 0..24 with no gaps");
      }
      Map<String, Long> windows = new LinkedHashMap<>();
      root.get("windows_ms")
          .properties()
          .forEach(e -> windows.put(e.getKey(), e.getValue().asLong()));
      Set<String> keywords = new HashSet<>();
      root.get("remit_keywords").values().forEach(k -> keywords.add(k.asString()));
      return new FeatureSpec(
          root.get("version").asString(),
          ZoneId.of(root.get("timezone").asString()),
          List.of(names),
          Map.copyOf(windows),
          Set.copyOf(keywords),
          Map.copyOf(missing),
          Map.copyOf(caps),
          reasonTable(List.of(names)));
    } catch (IOException e) {
      throw new UncheckedIOException(e);
    }
  }

  private static Map<String, ReasonRule> reasonTable(List<String> names) throws IOException {
    String file = "reason-codes.v1.yaml";
    try (InputStream in = FeatureSpec.class.getResourceAsStream(FOLDER + file)) {
      if (in == null) {
        throw new IllegalStateException(file + " is missing from the classpath");
      }
      Map<String, ReasonRule> table = YAML.readValue(in, ReasonTable.class).features();
      if (!names.containsAll(table.keySet())) {
        throw new IllegalStateException(file + " names a feature the spec doesn't have");
      }
      return Map.copyOf(table);
    }
  }

  public int index(String name) {
    int i = names.indexOf(name);
    if (i < 0) {
      throw new IllegalArgumentException("unknown feature " + name);
    }
    return i;
  }

  public long windowMs(String key) {
    return windowsMs.get(key);
  }
}
