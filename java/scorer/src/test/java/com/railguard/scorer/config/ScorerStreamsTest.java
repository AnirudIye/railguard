package com.railguard.scorer.config;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import java.time.Duration;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.Topology;
import org.junit.jupiter.api.Test;

class ScorerStreamsTest {

  private static ScorerProperties props() {
    return new ScorerProperties(
        new ScorerProperties.Kafka("localhost:9092"),
        new ScorerProperties.Topics("in", "out", "dlq", "h1", "h2", "shadow", "life"),
        Duration.ofDays(7),
        new ScorerProperties.Streams(true, "scorer-streams-test", 1, 100, "build/tmp/ss-test", 500),
        new ScorerProperties.Model(
            Duration.ofSeconds(30), false, Duration.ofSeconds(30), 6, Duration.ofSeconds(1)),
        new ScorerProperties.Registry("http://unused:8081", "fraud_gbm", Duration.ofSeconds(10)),
        new ScorerProperties.Reorder(0, 10));
  }

  @Test
  void passesFetchMaxWaitToTheMainConsumer() {
    assertThat(
            ScorerStreams.config(props())
                .get(StreamsConfig.mainConsumerPrefix(ConsumerConfig.FETCH_MAX_WAIT_MS_CONFIG)))
        .isEqualTo(500);
  }

  @Test
  void boundsRocksDbMemoryWithTheSharedSetter() {
    assertThat(ScorerStreams.config(props()).get(StreamsConfig.ROCKSDB_CONFIG_SETTER_CLASS_CONFIG))
        .isEqualTo(BoundedRocksDbConfig.class);
  }

  @Test
  void bindsKafkaStreamsClientMetrics() { // constructed, never started
    PrometheusMeterRegistry meters = new PrometheusMeterRegistry(PrometheusConfig.DEFAULT);
    ScorerStreams streams =
        new ScorerStreams(props(), meters, new Topology().addSource("src", "in"));
    try {
      assertThat(meters.scrape())
          .contains("kafka_consumer_fetch_manager_records_lag_max{")
          .contains("kafka_stream_thread_process_rate{");
    } finally {
      streams.stop();
    }
  }
}
