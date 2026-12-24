package com.railguard.scorer.config;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.binder.kafka.KafkaStreamsMetrics;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.streams.CloseOptions;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.Topology;
import org.springframework.context.SmartLifecycle;

/**
 * Runs the scorer topology for the life of the Spring context: exactly-once v2, persistent state
 * under the configured state directory (spec 9.2, ADR-008).
 */
public final class ScorerStreams implements SmartLifecycle {

  private final KafkaStreams streams;
  private final KafkaStreamsMetrics clientMetrics;
  private volatile boolean running;

  public ScorerStreams(ScorerProperties props, MeterRegistry meters, Topology topology) {
    this.streams = new KafkaStreams(topology, config(props));
    this.clientMetrics = new KafkaStreamsMetrics(streams);
    clientMetrics.bindTo(meters);
  }

  public static Properties config(ScorerProperties props) {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, props.streams().applicationId());
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, props.kafka().bootstrapServers());
    config.put(StreamsConfig.PROCESSING_GUARANTEE_CONFIG, StreamsConfig.EXACTLY_ONCE_V2);
    config.put(StreamsConfig.NUM_STREAM_THREADS_CONFIG, props.streams().threads());
    config.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, props.streams().commitIntervalMs());
    config.put(StreamsConfig.STATE_DIR_CONFIG, props.streams().stateDir());
    config.put(StreamsConfig.ROCKSDB_CONFIG_SETTER_CLASS_CONFIG, BoundedRocksDbConfig.class);
    config.put(StreamsConfig.DEFAULT_CLIENT_SUPPLIER_CONFIG, RejoiningClients.class);
    // A commit waits until Kafka answers, as sends already do. One that gave up would need a new
    // producer, and there can't be one while Kafka's name doesn't resolve (ADR-008).
    config.put(StreamsConfig.producerPrefix(ProducerConfig.MAX_BLOCK_MS_CONFIG), Long.MAX_VALUE);
    // The reorder buffers drain on wall-clock punctuations, which wait for the poll to return.
    config.put(
        StreamsConfig.POLL_MS_CONFIG, Math.min(100L, Math.max(1L, props.reorder().tickMs())));
    config.put(
        StreamsConfig.mainConsumerPrefix(ConsumerConfig.FETCH_MAX_WAIT_MS_CONFIG),
        props.streams().fetchMaxWaitMs());
    // While tasks move between scorers, Kafka Streams commits nothing on any of them, so decisions
    // stop (ADR-018). Each step waits for the members' next heartbeat, by default 3 s apart.
    config.put(StreamsConfig.mainConsumerPrefix(ConsumerConfig.HEARTBEAT_INTERVAL_MS_CONFIG), 300);
    // A killed scorer holds the move up this long, by default 45 s. After transaction.timeout.ms,
    // 10 s, the broker would throw out the scorers that wait for it as well.
    config.put(StreamsConfig.mainConsumerPrefix(ConsumerConfig.SESSION_TIMEOUT_MS_CONFIG), 10_000);
    return config;
  }

  public KafkaStreams.State state() {
    return streams.state();
  }

  @Override
  public void start() {
    streams.start();
    running = true;
  }

  /** Leaves the consumer group on a graceful stop, so a replacement takes over at once. */
  @Override
  public void stop() {
    streams.close(
        CloseOptions.groupMembershipOperation(CloseOptions.GroupMembershipOperation.LEAVE_GROUP)
            .withTimeout(Duration.ofSeconds(30)));
    clientMetrics.close();
    running = false;
  }

  @Override
  public boolean isRunning() {
    return running;
  }
}
