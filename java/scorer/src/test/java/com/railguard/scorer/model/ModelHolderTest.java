package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import com.railguard.scorer.features.FeatureSpec;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.Test;

/** The champion and shadow slots, swaps with a drain, and the rules-only fallback (spec 9.4). */
class ModelHolderTest {

  static final FeatureSpec SPEC = FeatureSpec.load();

  @Test
  void aSwapServesTheNewModelAtOnceAndClosesTheOldOneAfterTheDrain() throws Exception {
    SimpleMeterRegistry meters = new SimpleMeterRegistry();
    ModelHolder holder = new ModelHolder(meters, Duration.ofMillis(100));
    assertThat(holder.champion()).isEmpty();
    assertThat(meters.get("railguard_rules_only").gauge().value()).isEqualTo(1.0);
    LoadedModel first = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    LoadedModel second = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    holder.swapChampion(first);
    assertThat(meters.get("railguard_rules_only").gauge().value()).isEqualTo(0.0);
    holder.swapChampion(second);
    assertThat(holder.champion()).containsSame(second);
    assertThat(first.isClosed()).isFalse(); // in-flight calls may still use it
    await().atMost(Duration.ofSeconds(5)).until(first::isClosed);
    assertThat(second.isClosed()).isFalse();
    holder.close();
  }

  @Test
  void aSyncThatFinishesDuringShutdownSwapsWithoutAnError() throws Exception {
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofMillis(50));
    holder.swapChampion(LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC));
    LoadedModel next = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    holder.close();
    holder.swapChampion(next);
    assertThat(holder.champion()).containsSame(next);
  }

  @Test
  void theSameModelInBothSlotsIsNotClosedWhenOneSlotMovesOn() throws Exception {
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofMillis(50));
    LoadedModel model = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    holder.swapChampion(model);
    holder.setShadow(model);
    holder.setShadow(null);
    Thread.sleep(300);
    assertThat(model.isClosed()).isFalse();
    holder.close();
  }

  @Test
  void aModelThatLeavesBothSlotsDrainsFromTheLastRemoval() throws Exception { // spec 9.4
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(3));
    LoadedModel model = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    holder.swapChampion(model);
    holder.setShadow(model);
    holder.setShadow(null); // leaves the shadow slot
    Thread.sleep(1500);
    holder.swapChampion(LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC)); // and the champion
    Thread.sleep(2100); // past a drain from the first removal, not from the second
    assertThat(model.isClosed()).isFalse();
    List<Double> golden = model.meta().goldenVectors().get(0).features();
    float[] features = new float[golden.size()];
    for (int i = 0; i < features.length; i++) {
      features[i] = golden.get(i).floatValue();
    }
    assertThat(model.raw(features)).isBetween(0.0, 1.0); // an in-flight call still scores
    await().atMost(Duration.ofSeconds(5)).until(model::isClosed);
    holder.close();
  }

  @Test
  void exportsTheChampionAndShadowVersions() throws Exception {
    SimpleMeterRegistry meters = new SimpleMeterRegistry();
    ModelHolder holder = new ModelHolder(meters, Duration.ofSeconds(30));
    assertThat(versionGauge(meters, "champion")).isZero();
    assertThat(versionGauge(meters, "shadow")).isZero();
    LoadedModel model = LoadedModel.load(LoadedModelTest.TEST_MODEL, SPEC);
    holder.swapChampion(model);
    holder.setShadow(model);
    assertThat(versionGauge(meters, "champion")).isEqualTo(model.meta().version().doubleValue());
    assertThat(versionGauge(meters, "shadow")).isEqualTo(model.meta().version().doubleValue());
    holder.setShadow(null);
    assertThat(versionGauge(meters, "shadow")).isZero();
    assertThat(versionGauge(meters, "champion")).isPositive();
    holder.close();
  }

  private static double versionGauge(SimpleMeterRegistry meters, String slot) {
    return meters.get("railguard_model_version").tag("slot", slot).gauge().value();
  }
}
