package com.railguard.scorer.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** Typed scorer settings from application.yml (the scorer.* keys). */
@ConfigurationProperties("scorer")
public record ScorerProperties(
    Kafka kafka, Topics topics, Duration dedupeRetention, Streams streams) {

  /** Where the broker is. */
  public record Kafka(String bootstrapServers) {}

  /** Topic names (spec 6.1). */
  public record Topics(String inbound, String decisions, String dlq, String hop1, String hop2) {}

  /** Kafka Streams runtime settings (spec 9.2). */
  public record Streams(
      boolean enabled, String applicationId, int threads, long commitIntervalMs, String stateDir) {}
}
