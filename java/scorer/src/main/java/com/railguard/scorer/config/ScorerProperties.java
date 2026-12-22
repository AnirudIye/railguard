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
    Registry registry,
    Reorder reorder) {

  /** Where the broker is. */
  public record Kafka(String bootstrapServers) {}

  /** Topic names (spec 6.1). */
  public record Topics(
      String inbound,
      String decisions,
      String dlq,
      String hop1,
      String hop2,
      String shadow,
      String lifecycle) {}

  /** Kafka Streams runtime settings (spec 9.2); fetchMaxWaitMs is the main consumer's. */
  public record Streams(
      boolean enabled,
      String applicationId,
      int threads,
      long commitIntervalMs,
      String stateDir,
      int fetchMaxWaitMs) {}

  /**
   * Serving the models (spec 9.4): the drain before a replaced session closes, whether startup
   * needs a champion, how often the slots are synced with registry-api (plan D4), and the startup
   * attempts and the first backoff between them, which doubles.
   */
  public record Model(
      Duration drain,
      boolean requireModel,
      Duration retry,
      int startupAttempts,
      Duration startupBackoff) {}

  /** Where registry-api is, the model this scorer serves, and how long one exchange may take. */
  public record Registry(String url, String modelName, Duration timeout) {}

  /**
   * The event-time reorder buffer in front of each hop (ADR-010, ADR-018): how long a record waits
   * for a task that sends nothing, and how often the buffers are checked. A grace of 0 turns the
   * buffers off, which only tests and the latency sweep do: features then depend on the order in
   * which records arrive.
   */
  public record Reorder(long graceMs, long tickMs) {}
}
