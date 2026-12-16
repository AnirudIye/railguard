package com.railguard.scorer.features;

import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** The 25 features of one payment, in spec order, as doubles (spec 8.1). */
public final class FeatureVector {

  private final FeatureSpec spec;
  private final double[] values;

  public FeatureVector(FeatureSpec spec, double[] values) {
    if (values.length != FeatureSpec.SIZE) {
      throw new IllegalArgumentException("a feature vector has 25 values, not " + values.length);
    }
    this.spec = spec;
    this.values = values.clone();
  }

  public double get(String name) {
    return values[spec.index(name)];
  }

  public double get(int index) {
    return values[index];
  }

  /** By name, for the rule engine. */
  public Map<String, Double> asMap() {
    Map<String, Double> map = new LinkedHashMap<>();
    for (int i = 0; i < values.length; i++) {
      map.put(spec.names().get(i), values[i]);
    }
    return map;
  }

  /** The model's input: each double cast to float once (M3's float32 boundary). */
  public float[] asFloats() {
    float[] out = new float[values.length];
    for (int i = 0; i < values.length; i++) {
      out[i] = (float) values[i];
    }
    return out;
  }

  /** This v1 vector as target's spec sees it: each capped feature at min(value, cap). */
  public FeatureVector forSpec(FeatureSpec target) {
    double[] out = values.clone();
    target
        .caps()
        .forEach((name, cap) -> out[target.index(name)] = Math.min(out[target.index(name)], cap));
    return new FeatureVector(target, out);
  }

  public List<Double> asList() {
    return Arrays.stream(values).boxed().toList();
  }

  public double[] toArray() {
    return values.clone();
  }
}
