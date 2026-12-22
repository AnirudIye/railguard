package com.railguard.scorer.model;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureSpec.ReasonRule;
import com.railguard.scorer.features.FeatureVector;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;
import java.util.function.Function;
import java.util.stream.Stream;

/**
 * Reason codes (spec 9.5, ADR-017): what raised the model's score for one payment. For each feature
 * the payment is scored again with that one value at its median on legitimate training payments;
 * the 3 features whose own values raised the score most give their codes. A code is always true of
 * the value it is given for (reason-codes.v1.yaml), so a feature with nothing true to say gives
 * none, and the next one doesn't take its place. rg_train.codes is the Python copy.
 */
public final class ReasonCodes {

  public static final int MAX = 3;

  private ReasonCodes() {}

  /** The rules' codes first, then the model's: no code twice, at most 3. */
  public static List<String> join(List<String> ruleCodes, List<String> modelCodes) {
    return Stream.concat(ruleCodes.stream(), modelCodes.stream()).distinct().limit(MAX).toList();
  }

  /** The model's own codes for a payment, from the vector of the model's feature spec. */
  public static List<String> ofModel(FeatureVector v, LoadedModel model) {
    return ofModel(v, model.meta().reasonReference(), model.spec(), model::raw);
  }

  static List<String> ofModel(
      FeatureVector v,
      List<ModelMeta.ReasonRef> refs,
      FeatureSpec spec,
      Function<float[][], double[]> score) {
    float[] x = v.asFloats();
    List<ModelMeta.ReasonRef> swappable = refs.stream().filter(r -> r.p50() != null).toList();
    float[][] rows = new float[swappable.size() + 1][];
    rows[0] = x;
    for (int i = 0; i < swappable.size(); i++) {
      rows[i + 1] = x.clone();
      rows[i + 1][spec.index(swappable.get(i).name())] = swappable.get(i).p50().floatValue();
    }
    double[] scores = score.apply(rows);
    List<Raised> raised = new ArrayList<>();
    for (int i = 0; i < swappable.size(); i++) {
      double by = scores[0] - scores[i + 1];
      if (by > 0) {
        raised.add(new Raised(swappable.get(i), by));
      }
    }
    raised.sort(Comparator.comparingDouble(Raised::by).reversed()); // stable: ties in spec order
    return raised.stream()
        .limit(MAX)
        .flatMap(r -> code(r.ref(), x[spec.index(r.ref().name())], spec).stream())
        .distinct()
        .toList();
  }

  private record Raised(ModelMeta.ReasonRef ref, double by) {}

  private static Optional<String> code(ModelMeta.ReasonRef ref, float value, FeatureSpec spec) {
    ReasonRule rule = spec.reasonRules().get(ref.name());
    return rule == null
        ? Optional.empty()
        : rule.code(value, ref.p50().floatValue(), spec.missingValues().get(ref.name()));
  }
}
