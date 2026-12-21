package com.railguard.scorer.metrics;

import static org.assertj.core.api.Assertions.assertThat;

import org.apache.kafka.streams.KafkaStreams.State;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import org.springframework.boot.health.contributor.Status;

/** Liveness rides out rebalances and restarts only a dead client (M9 Review Focus 1). */
class StreamsLivenessIndicatorTest {

  private static Status status(State state, boolean started) {
    return new StreamsLivenessIndicator(() -> state, () -> started).health().getStatus();
  }

  @ParameterizedTest
  @EnumSource(
      value = State.class,
      names = {"CREATED", "REBALANCING", "RUNNING", "PENDING_SHUTDOWN"})
  void upWhileTheClientLives(State state) {
    assertThat(status(state, true)).isEqualTo(Status.UP);
  }

  @ParameterizedTest
  @EnumSource(
      value = State.class,
      names = {"ERROR", "PENDING_ERROR"})
  void downOnAFatalError(State state) {
    assertThat(status(state, true)).isEqualTo(Status.DOWN);
  }

  @ParameterizedTest
  @EnumSource(
      value = State.class,
      names = {"NOT_RUNNING"})
  void notRunningIsDownOnlyAfterStart(State state) {
    assertThat(status(state, false)).isEqualTo(Status.UP);
    assertThat(status(state, true)).isEqualTo(Status.DOWN);
  }
}
