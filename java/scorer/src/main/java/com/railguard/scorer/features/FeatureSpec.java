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
 * The feature spec, contracts/features/features.v1.yaml (spec 8.1): the 25 names in index order,
 * the window lengths, the timezone, the remittance keywords and each feature's sentinel
 * (missing_value), if any. Python reads the same file.
 */
public record FeatureSpec(
    String version,
    ZoneId zone,
    List<String> names,
    Map<String, Long> windowsMs,
    Set<String> remitKeywords,
    Map<String, Double> missingValues) {

  public static final int SIZE = 25;
  private static final String RESOURCE = "/contracts/features/features.v1.yaml";

  public static FeatureSpec load() {
    try (InputStream in = FeatureSpec.class.getResourceAsStream(RESOURCE)) {
      if (in == null) {
        throw new IllegalStateException("features.v1.yaml is missing from the classpath");
      }
      JsonNode root = YAMLMapper.builder().build().readTree(in);
      String[] names = new String[root.get("features").size()];
      Map<String, Double> missing = new LinkedHashMap<>();
      for (JsonNode f : root.get("features").values()) {
        names[f.get("index").asInt()] = f.get("name").asString();
        if (!f.get("missing_value").isNull()) {
          missing.put(f.get("name").asString(), f.get("missing_value").asDouble());
        }
      }
      if (names.length != SIZE || Arrays.asList(names).contains(null)) {
        throw new IllegalStateException("features.v1.yaml needs indexes 0..24 with no gaps");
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
          Map.copyOf(missing));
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
