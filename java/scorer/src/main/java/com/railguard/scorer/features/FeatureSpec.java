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
import java.util.Set;
import tools.jackson.databind.JsonNode;
import tools.jackson.dataformat.yaml.YAMLMapper;

/**
 * A feature spec, contracts/features/features.vN.yaml (spec 8.1): the 25 names in index order, the
 * window lengths, the timezone, the remittance keywords, each feature's sentinel (missing_value),
 * if any, and each feature's cap, if any. Python reads the same files. The scorer computes v1; a
 * later version's vector is v1's with min(value, cap) on each capped feature (ADR-014).
 */
public record FeatureSpec(
    String version,
    ZoneId zone,
    List<String> names,
    Map<String, Long> windowsMs,
    Set<String> remitKeywords,
    Map<String, Double> missingValues,
    Map<String, Double> caps) {

  public static final int SIZE = 25;

  /** features.v1.yaml, the vector the scorer computes and the rules read. */
  public static FeatureSpec load() {
    return load("v1");
  }

  /** features.{version}.yaml; IllegalArgumentException if the classpath has no such file. */
  public static FeatureSpec load(String version) {
    String file = "features." + version + ".yaml";
    try (InputStream in = FeatureSpec.class.getResourceAsStream("/contracts/features/" + file)) {
      if (in == null) {
        throw new IllegalArgumentException(file + " is missing from the classpath");
      }
      JsonNode root = YAMLMapper.builder().build().readTree(in);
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
          Map.copyOf(caps));
    } catch (IOException e) {
      throw new UncheckedIOException(e);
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
