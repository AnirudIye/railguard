package com.railguard.scorer.metrics;

import com.railguard.scorer.config.ScorerStreams;
import java.util.function.BooleanSupplier;
import java.util.function.Supplier;
import org.apache.kafka.streams.KafkaStreams.State;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.stereotype.Component;

/**
 * The liveness member (contributor streamsLiveness): UP through CREATED, REBALANCING and RUNNING,
 * DOWN once the client is dead (ERROR, PENDING_ERROR, or NOT_RUNNING after a start), so Kubernetes
 * restarts the pod instead of leaving a client that will never process again.
 */
@Component("streamsLiveness")
public class StreamsLivenessIndicator implements HealthIndicator {

  private final Supplier<State> state; // null with Streams off
  private final BooleanSupplier started;

  @Autowired
  public StreamsLivenessIndicator(ObjectProvider<ScorerStreams> streams) {
    ScorerStreams s = streams.getIfAvailable();
    this.state = s == null ? null : s::state;
    this.started = s == null ? () -> false : s::isRunning;
  }

  StreamsLivenessIndicator(Supplier<State> state, BooleanSupplier started) {
    this.state = state;
    this.started = started;
  }

  @Override
  public Health health() {
    if (state == null) {
      return Health.up().withDetail("state", "DISABLED").build();
    }
    State s = state.get();
    boolean dead =
        s == State.ERROR
            || s == State.PENDING_ERROR
            || (s == State.NOT_RUNNING && started.getAsBoolean());
    return (dead ? Health.down() : Health.up()).withDetail("state", s.name()).build();
  }
}
