package com.railguard.scorer.model;

import java.util.List;

/**
 * The isotonic calibration as a table (spec 8.5, ADR-005). apply copies numpy.interp step by step,
 * the one interpolation Python and Java both run: clamp outside the table, take the last threshold
 * at or below x (the last of tied ones), return its value on an exact hit, and otherwise
 * interpolate linearly. No fused multiply-add.
 */
public final class Calibration {

  private final double[] t;
  private final double[] v;

  public Calibration(List<Double> thresholds, List<Double> values) {
    if (thresholds.isEmpty() || thresholds.size() != values.size()) {
      throw new IllegalArgumentException("a calibration table needs matching, non-empty columns");
    }
    t = thresholds.stream().mapToDouble(Double::doubleValue).toArray();
    v = values.stream().mapToDouble(Double::doubleValue).toArray();
    for (int i = 1; i < t.length; i++) {
      if (t[i] < t[i - 1]) {
        throw new IllegalArgumentException("calibration thresholds must not decrease");
      }
    }
  }

  public double apply(double x) {
    int n = t.length;
    if (x < t[0]) {
      return v[0];
    }
    if (x > t[n - 1]) {
      return v[n - 1];
    }
    int lo = 0;
    int hi = n - 1; // invariant: t[lo] <= x; find the last such index
    while (lo < hi) {
      int mid = (lo + hi + 1) >>> 1;
      if (t[mid] <= x) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    if (lo == n - 1 || t[lo] == x) {
      return v[lo];
    }
    double slope = (v[lo + 1] - v[lo]) / (t[lo + 1] - t[lo]);
    return slope * (x - t[lo]) + v[lo];
  }
}
