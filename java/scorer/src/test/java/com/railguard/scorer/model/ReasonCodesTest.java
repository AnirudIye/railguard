package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureVector;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

/** Reason codes (spec 9.5, ADR-017). test_rg_train_export.py runs the same cases in Python. */
class ReasonCodesTest {

  static final FeatureSpec SPEC = FeatureSpec.load();

  static final Map<String, Double> MEDIANS =
      Map.of(
          "dbt_new_payee", 0.0,
          "is_night", 0.0,
          "pair_count_90d", 9.0,
          "amount_log", 4.0,
          "dbt_secs_since_last_in", 5_000.0,
          "hour_local", 12.0,
          "cdt_in_count_24h", 74.0,
          "cdt_distinct_senders_24h", 51.0,
          "dbt_amount_ratio_median", 1.0,
          "pair_secs_since_last", 9_000.0);

  static final Map<String, Double> WEIGHTS =
      Map.of(
          "dbt_new_payee", 9.0,
          "is_night", 5.0,
          "pair_count_90d", -0.7,
          "amount_log", 0.6,
          "dbt_secs_since_last_in", -0.001,
          "hour_local", -3.0,
          "cdt_in_count_24h", -0.02,
          "cdt_distinct_senders_24h", -0.04,
          "dbt_amount_ratio_median", 1.5,
          "pair_secs_since_last", -0.01);

  /** A stand-in model whose score is a weighted sum, so each value's share of it is known. */
  static double[] score(float[][] rows) {
    return Arrays.stream(rows)
        .mapToDouble(row -> {
          double sum = 0;
          for (int i = 0; i < row.length; i++) {
            sum += WEIGHTS.getOrDefault(SPEC.names().get(i), 1.0) * row[i];
          }
          return sum;
        })
        .toArray();
  }

  static List<String> codes(Map<String, Double> values) {
    double[] v = new double[FeatureSpec.SIZE];
    MEDIANS.forEach((name, median) -> v[SPEC.index(name)] = median);
    values.forEach((name, value) -> v[SPEC.index(name)] = value);
    List<ModelMeta.ReasonRef> refs =
        SPEC.names().stream()
            .map(n -> new ModelMeta.ReasonRef(n, null, MEDIANS.get(n), null, 0, null, "none"))
            .toList();
    return ReasonCodes.ofModel(new FeatureVector(SPEC, v), refs, SPEC, ReasonCodesTest::score);
  }

  static Stream<Arguments> cases() {
    return Stream.of(
        Arguments.of("nothing off its median", Map.of(), List.of()),
        Arguments.of(
            "most raised first",
            Map.of("dbt_new_payee", 1.0, "is_night", 1.0),
            List.of("NEW_PAYEE", "NIGHT_TIME")),
        Arguments.of(
            "one code once, and three features, not three codes",
            Map.of("dbt_new_payee", 1.0, "is_night", 1.0, "amount_log", 9.0, "pair_count_90d", 0.0),
            List.of("NEW_PAYEE", "NIGHT_TIME")),
        Arguments.of(
            "the side of the median the payment is on",
            Map.of("cdt_distinct_senders_24h", 1.0, "cdt_in_count_24h", 1.0),
            List.of("QUIET_PAYEE")),
        Arguments.of(
            "a top feature with no code isn't replaced",
            Map.of("hour_local", 3.0, "is_night", 1.0, "dbt_new_payee", 1.0, "amount_log", 9.0),
            List.of("NEW_PAYEE", "NIGHT_TIME")),
        Arguments.of("a value that lowers the score", Map.of("amount_log", 1.0), List.of()),
        Arguments.of("above the median, not $1,000", Map.of("amount_log", 5.0), List.of()),
        Arguments.of(
            "exactly $1,000", Map.of("amount_log", Math.log1p(1_000)), List.of("AMOUNT_HIGH")),
        Arguments.of("a cent under $1,000", Map.of("amount_log", Math.log1p(999.99)), List.of()),
        Arguments.of("paid before, if rarely", Map.of("pair_count_90d", 5.0), List.of()),
        Arguments.of("not paid for 90 days", Map.of("pair_count_90d", 0.0), List.of("NEW_PAYEE")),
        Arguments.of("under twice the usual", Map.of("dbt_amount_ratio_median", 1.5), List.of()),
        Arguments.of(
            "exactly twice the usual",
            Map.of("dbt_amount_ratio_median", 2.0),
            List.of("AMOUNT_VS_HISTORY")),
        Arguments.of(
            "never paid before", Map.of("pair_secs_since_last", -1.0), List.of("NEW_PAYEE")),
        Arguments.of("never received", Map.of("dbt_secs_since_last_in", -1.0), List.of()),
        Arguments.of(
            "received a minute ago",
            Map.of("dbt_secs_since_last_in", 60.0),
            List.of("FAST_FORWARDING")),
        Arguments.of("no median to compare with", Map.of("dbt_out_count_1h", 9.0), List.of()));
  }

  @ParameterizedTest(name = "{0}")
  @MethodSource("cases")
  void namesWhatRaisedTheScore(String what, Map<String, Double> values, List<String> expected) {
    assertThat(codes(values)).as(what).isEqualTo(expected);
  }

  @Test
  void ruleCodesComeFirstAndTheListStopsAtThree() {
    assertThat(
            ReasonCodes.join(
                List.of("NEW_PAYEE_HIGH_AMOUNT", "YOUNG_ACCOUNT"),
                List.of("YOUNG_ACCOUNT", "QUIET_PAYEE", "NIGHT_TIME")))
        .containsExactly("NEW_PAYEE_HIGH_AMOUNT", "YOUNG_ACCOUNT", "QUIET_PAYEE");
  }
}
