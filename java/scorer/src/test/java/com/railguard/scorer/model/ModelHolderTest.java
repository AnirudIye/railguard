package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.FeatureSpec;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Path;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** The champion and shadow slots, swaps with a drain, and the rules-only fallback (spec 9.4). */
class ModelHolderTest {

  static final FeatureSpec SPEC = FeatureSpec.load();
  @TempDir Path tmp;

  static ScorerProperties.Model config(String dir, boolean require) {
    return new ScorerProperties.Model(
        dir, "", Duration.ofMillis(100), require, Duration.ofSeconds(30));
  }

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
  void withNoModelTheSourceLeavesTheHolderEmpty() {
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofMillis(100));
    try (FileModelSource source =
        new FileModelSource(holder, config(tmp.resolve("none").toString(), false), SPEC)) {
      source.start();
      assertThat(holder.champion()).isEmpty();
    }
  }

  @Test
  void requireModelRefusesToStartWithoutOne() {
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofMillis(100));
    try (FileModelSource source =
        new FileModelSource(holder, config(tmp.resolve("none").toString(), true), SPEC)) {
      assertThatThrownBy(source::start).isInstanceOf(IllegalStateException.class);
    }
  }

  @Test
  void theSourceLoadsTheConfiguredFolder() {
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofMillis(100));
    try (FileModelSource source =
        new FileModelSource(holder, config(LoadedModelTest.TEST_MODEL.toString(), true), SPEC)) {
      source.start();
      assertThat(holder.champion()).isPresent();
    }
    holder.close();
  }
}
