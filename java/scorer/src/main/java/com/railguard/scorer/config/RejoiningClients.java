package com.railguard.scorer.config;

import java.time.Duration;
import java.util.Map;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerRecords;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.Producer;
import org.apache.kafka.common.KafkaException;
import org.apache.kafka.common.protocol.Errors;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.streams.errors.TaskMigratedException;
import org.apache.kafka.streams.processor.internals.DefaultKafkaClientSupplier;

/**
 * Kafka Streams' own clients, except that a thread leaves the group and joins it again, with a new
 * producer, after a commit or a send timed out. Kafka Streams 4.4.0 would rebuild the thread's
 * tasks and ask for a rebalance instead. A rebuilt task that the rebalance replaces before it has
 * started doesn't go back to the last commit, so payments it had read are never decided. The old
 * producer can also refuse the next record, which stops the scorer.
 */
public final class RejoiningClients extends DefaultKafkaClientSupplier {

  /** What Kafka Streams calls it. A test forces this case, so a new name can't go unnoticed. */
  private static final String REBUILT = "Active tasks corrupted";

  /** The one answer from a broker that is still loading its groups that stops Kafka's consumer. */
  private static final String STILL_LOADING =
      "Unexpected error from SyncGroup: " + Errors.COORDINATOR_LOAD_IN_PROGRESS.message();

  @Override
  public Consumer<byte[], byte[]> getConsumer(Map<String, Object> config) {
    return new KafkaConsumer<>(config, new ByteArrayDeserializer(), new ByteArrayDeserializer()) {
      @Override
      public void enforceRebalance(String reason) {
        if (REBUILT.equals(reason)) {
          throw new TaskMigratedException(reason); // as when fenced: drops all tasks and positions
        }
        super.enforceRebalance(reason);
      }

      @Override
      public ConsumerRecords<byte[], byte[]> poll(Duration timeout) {
        try {
          return super.poll(timeout);
        } catch (KafkaException e) {
          if (STILL_LOADING.equals(e.getMessage())) {
            return ConsumerRecords.empty(); // it has asked to join again, so the next poll does
          }
          throw e;
        }
      }
    };
  }

  /**
   * Kafka's own close() waits until the broker answers. After a commit timed out it can go on
   * waiting even then, and the thread with it. The next producer has the same transactional ID, so
   * it ends whatever this one leaves open.
   */
  @Override
  public Producer<byte[], byte[]> getProducer(Map<String, Object> config) {
    return new KafkaProducer<>(config, new ByteArraySerializer(), new ByteArraySerializer()) {
      @Override
      public void close() {
        close(Duration.ofSeconds(5));
      }
    };
  }
}
