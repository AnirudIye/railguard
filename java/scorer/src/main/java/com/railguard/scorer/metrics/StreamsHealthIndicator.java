package com.railguard.scorer.metrics;

import com.railguard.scorer.config.ScorerStreams;
import org.apache.kafka.streams.KafkaStreams;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBean;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.stereotype.Component;

/** Healthy only while Kafka Streams is RUNNING, so the compose healthcheck waits for the stream. */
@Component
@ConditionalOnBean(ScorerStreams.class)
public class StreamsHealthIndicator implements HealthIndicator {

  private final ScorerStreams streams;

  public StreamsHealthIndicator(ScorerStreams streams) {
    this.streams = streams;
  }

  @Override
  public Health health() {
    KafkaStreams.State state = streams.state();
    Health.Builder health = state == KafkaStreams.State.RUNNING ? Health.up() : Health.down();
    return health.withDetail("state", state.name()).build();
  }
}
