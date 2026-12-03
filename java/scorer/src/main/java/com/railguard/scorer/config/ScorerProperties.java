package com.railguard.scorer.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** Typed scorer settings from application.yml (the scorer.* keys). */
@ConfigurationProperties("scorer")
public record ScorerProperties(
    Kafka kafka,
    Topics topics,
    Duration dedupeRetention,
    Streams streams,
    Model model,
    Reorder reorder) {

  /** Where the broker is. */
  public record Kafka(String bootstrapServers) {}

  /** Topic names (spec 6.1). */
  public record Topics(
      String inbound, String decisions, String dlq, String hop1, String hop2, String shadow) {}

  /** Kafka Streams runtime settings (spec 9.2). */
  public record Streams(
      boolean enabled, String applicationId, int threads, long commitIntervalMs, String stateDir) {}

  /**
   * Where the model comes from until M6's registry (spec 9.4; a stub): the champion's and shadow's
   * artifacts/v<N> folders (blank for none), the drain before a replaced session closes, whether
   * startup needs a model, and how often a missing one is retried.
   */
  public record Model(
      String dir, String shadowDir, Duration drain, boolean requireModel, Duration retry) {}

  /**
   * The event-time reorder buffer in front of each hop (ADR-010): how long a record waits for
   * earlier ones (0 processes it at once) and how often the buffers are checked.
   */
  public record Reorder(long graceMs, long tickMs) {}
}
