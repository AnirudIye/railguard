package com.railguard.scorer.metrics;

import com.railguard.scorer.config.ScorerStreams;
import org.apache.kafka.streams.KafkaStreams;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.stereotype.Component;

/**
 * Healthy only while Kafka Streams is RUNNING: a readiness member, so traffic waits for the stream.
 * With Streams off it reports DOWN, state DISABLED, so the readiness group stays valid.
 */
@Component
public class StreamsHealthIndicator implements HealthIndicator {

  private final ScorerStreams streams;

  public StreamsHealthIndicator(ObjectProvider<ScorerStreams> streams) {
    this.streams = streams.getIfAvailable();
  }

  @Override
  public Health health() {
    if (streams == null) {
      return Health.down().withDetail("state", "DISABLED").build();
    }
    KafkaStreams.State state = streams.state();
    return (state == KafkaStreams.State.RUNNING ? Health.up() : Health.down())
        .withDetail("state", state.name())
        .build();
  }
}
