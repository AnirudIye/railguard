package com.railguard.scorer.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.ReorderBuffer;
import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import java.time.Duration;
import java.util.Map;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.producer.ProducerConfig;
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

  /**
   * No scorer decides anything while tasks move between them (ADR-018). A move that outlasts the
   * producers' transactions also costs the healthy scorers their tasks, and payments mustn't give
   * up on a killed scorer's tasks before another scorer has loaded them.
   */
  @Test
  void tasksMoveQuicklyBetweenScorers() {
    StreamsConfig config = new StreamsConfig(ScorerStreams.config(props()));
    Map<String, Object> consumer = config.getMainConsumerConfigs("group", "client", 1);
    assertThat(consumer).containsEntry(ConsumerConfig.HEARTBEAT_INTERVAL_MS_CONFIG, 300);
    assertThat((Integer) consumer.get(ConsumerConfig.SESSION_TIMEOUT_MS_CONFIG))
        .isLessThanOrEqualTo(
            (Integer)
                config.getProducerConfigs("client").get(ProducerConfig.TRANSACTION_TIMEOUT_CONFIG))
        .isLessThan((int) ReorderBuffer.LIMIT_MS / 4);
  }

  /**
   * Kafka Streams has sends wait out an outage. A commit that gave up would need a new producer,
   * and there can't be one while Kafka's name doesn't resolve.
   */
  @Test
  void commitsWaitOutAnOutageAsSendsDo() {
    assertThat(new StreamsConfig(ScorerStreams.config(props())).getProducerConfigs("client"))
        .containsEntry(ProducerConfig.DELIVERY_TIMEOUT_MS_CONFIG, Integer.MAX_VALUE)
        .containsEntry(ProducerConfig.MAX_BLOCK_MS_CONFIG, Long.MAX_VALUE);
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
