package com.railguard.scorer.model;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureVector;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Reason codes (spec 9.5). The codes of rules that fired come first; then the codes of unusual
 * features, by global importance; no code twice, at most 3. Unusual follows PROGRESS Open item 8's
 * option B: direction up when the value is at or above p99 and above p50, direction down when at or
 * below p01 and below p50. A sentinel value, and a feature with no code, never is.
 */
public final class ReasonCodes {

  public static final int MAX = 3;

  private ReasonCodes() {}

  public static List<String> from(
      List<String> ruleCodes, FeatureVector v, List<ModelMeta.ReasonRef> refs, FeatureSpec spec) {
    Set<String> codes = new LinkedHashSet<>(ruleCodes);
    codes.addAll(unusual(v, refs, spec));
    return codes.stream().limit(MAX).toList();
  }

  /** The unusual features' codes, most important first, without repeats. */
  public static List<String> unusual(
      FeatureVector v, List<ModelMeta.ReasonRef> refs, FeatureSpec spec) {
    List<ModelMeta.ReasonRef> hits = new ArrayList<>();
    for (ModelMeta.ReasonRef ref : refs) {
      if (ref.reasonCode() != null && isUnusual(v.get(ref.name()), ref, spec)) {
        hits.add(ref);
      }
    }
    hits.sort(Comparator.comparingDouble(ModelMeta.ReasonRef::importance).reversed());
    return hits.stream().map(ModelMeta.ReasonRef::reasonCode).distinct().toList();
  }

  private static boolean isUnusual(double value, ModelMeta.ReasonRef ref, FeatureSpec spec) {
    Double sentinel = spec.missingValues().get(ref.name());
    if (sentinel != null && value == sentinel) {
      return false;
    }
    return switch (ref.direction()) {
      case "up" ->
          ref.p99() != null && ref.p50() != null && value >= ref.p99() && value > ref.p50();
      case "down" ->
          ref.p01() != null && ref.p50() != null && value <= ref.p01() && value < ref.p50();
      default -> false;
    };
  }
}
