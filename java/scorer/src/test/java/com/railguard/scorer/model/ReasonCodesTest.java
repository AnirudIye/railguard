package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureVector;
import java.util.List;
import org.junit.jupiter.api.Test;

/** Reason codes (spec 9.5) under PROGRESS Open item 8's option B rule. */
class ReasonCodesTest {

  static final FeatureSpec SPEC = FeatureSpec.load();

  static ModelMeta.ReasonRef ref(
      String name, double p01, double p50, double p99, double imp, String code, String dir) {
    return new ModelMeta.ReasonRef(name, p01, p50, p99, imp, code, dir);
  }

  static final List<ModelMeta.ReasonRef> REFS =
      List.of(
          ref("dbt_new_payee", 0, 0, 1, 0.9, "NEW_PAYEE", "up"), // a flag at its maximum
          ref("is_night", 0, 0, 1, 0.5, "NIGHT_TIME", "up"),
          ref("remit_keyword", 0, 0, 0, 0.1, "REMITTANCE_KEYWORD", "up"), // p99 equals p50
          ref("pair_count_90d", 0, 9, 137, 0.7, "NEW_PAYEE", "down"),
          ref("dbt_secs_since_last_in", 27, 5_000, 1e6, 0.8, "FAST_FORWARDING", "down"),
          ref("amount_log", 1, 4, 8, 0.6, "AMOUNT_HIGH", "up"),
          ref("hour_local", 0, 12, 23, 0.95, null, "none"));

  static FeatureVector vector(Object... namesAndValues) {
    double[] v = new double[FeatureSpec.SIZE];
    v[SPEC.index("pair_count_90d")] = 5; // ordinary unless a test sets it
    v[SPEC.index("dbt_secs_since_last_in")] = 9_000;
    v[SPEC.index("amount_log")] = 4;
    for (int i = 0; i < namesAndValues.length; i += 2) {
      v[SPEC.index((String) namesAndValues[i])] = ((Number) namesAndValues[i + 1]).doubleValue();
    }
    return new FeatureVector(SPEC, v);
  }

  @Test
  void flagsAtTheirMaximumAndRareFlagsWhenSetAreUnusual() {
    assertThat(ReasonCodes.unusual(vector("dbt_new_payee", 1, "is_night", 1), REFS, SPEC))
        .containsExactly("NEW_PAYEE", "NIGHT_TIME");
    assertThat(ReasonCodes.unusual(vector("remit_keyword", 1), REFS, SPEC))
        .containsExactly("REMITTANCE_KEYWORD");
    assertThat(ReasonCodes.unusual(vector(), REFS, SPEC)).isEmpty(); // p99 == p50 == 0: not when 0
  }

  @Test
  void downFeaturesAtTheirLowerEdgeCountAndASentinelNeverDoes() {
    assertThat(ReasonCodes.unusual(vector("pair_count_90d", 0), REFS, SPEC))
        .containsExactly("NEW_PAYEE");
    assertThat(ReasonCodes.unusual(vector("dbt_secs_since_last_in", 27), REFS, SPEC))
        .containsExactly("FAST_FORWARDING");
    assertThat(ReasonCodes.unusual(vector("dbt_secs_since_last_in", -1), REFS, SPEC)).isEmpty();
  }

  @Test
  void orderedByImportanceWithoutRepeatsAndNoneHasNoCode() {
    FeatureVector v =
        vector(
            "dbt_new_payee",
            1,
            "pair_count_90d",
            0,
            "dbt_secs_since_last_in",
            10,
            "amount_log",
            9,
            "hour_local",
            3);
    assertThat(ReasonCodes.unusual(v, REFS, SPEC))
        .containsExactly("NEW_PAYEE", "FAST_FORWARDING", "AMOUNT_HIGH");
  }

  @Test
  void ruleCodesComeFirstAndTheListStopsAtThree() {
    FeatureVector v = vector("dbt_new_payee", 1, "is_night", 1, "amount_log", 9);
    assertThat(ReasonCodes.from(List.of("NEW_PAYEE_HIGH_AMOUNT", "YOUNG_ACCOUNT"), v, REFS, SPEC))
        .containsExactly("NEW_PAYEE_HIGH_AMOUNT", "YOUNG_ACCOUNT", "NEW_PAYEE");
    assertThat(ReasonCodes.from(List.of(), v, REFS, SPEC))
        .containsExactly("NEW_PAYEE", "AMOUNT_HIGH", "NIGHT_TIME");
  }
}
