package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.Arrays;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** features.v2 (ADR-014): v1 with both account ages capped at 14 days. */
class FeatureSpecTest {

  @Test
  void v2CapsBothAgesAndKeepsV1sNames() {
    FeatureSpec v1 = FeatureSpec.load();
    FeatureSpec v2 = FeatureSpec.load("v2");
    assertThat(v1.version()).isEqualTo("v1");
    assertThat(v1.caps()).isEmpty();
    assertThat(v2.version()).isEqualTo("v2");
    assertThat(v2.caps()).isEqualTo(Map.of("dbt_age_days", 14.0, "cdt_age_days", 14.0));
    assertThat(v2.names()).isEqualTo(v1.names());
    assertThat(v2.missingValues()).isEqualTo(v1.missingValues());
  }

  @Test
  void anUnknownVersionIsRefused() {
    assertThatThrownBy(() -> FeatureSpec.load("v9"))
        .isInstanceOf(IllegalArgumentException.class)
        .hasMessageContaining("features.v9.yaml");
  }

  @Test
  void forSpecCapsOnlyTheCappedFeatures() {
    FeatureSpec v1 = FeatureSpec.load();
    FeatureSpec v2 = FeatureSpec.load("v2");
    double[] values = new double[FeatureSpec.SIZE];
    Arrays.fill(values, 30.0);
    values[v1.index("cdt_age_days")] = 3.0;
    FeatureVector raw = new FeatureVector(v1, values);
    FeatureVector capped = raw.forSpec(v2);
    assertThat(capped.get("dbt_age_days")).isEqualTo(14.0);
    assertThat(capped.get("cdt_age_days")).isEqualTo(3.0);
    assertThat(capped.get("amount_log")).isEqualTo(30.0);
    assertThat(raw.get("dbt_age_days")).isEqualTo(30.0);
    assertThat(raw.forSpec(v1).asList()).isEqualTo(raw.asList());
  }
}
