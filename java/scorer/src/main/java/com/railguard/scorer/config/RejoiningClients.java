package com.railguard.scorer.config;

import java.time.Duration;
import java.util.Map;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerRecords;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.Producer;
import org.apache.kafka.common.KafkaException;
import org.apache.kafka.common.errors.ProducerFencedException;
import org.apache.kafka.common.protocol.Errors;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.streams.errors.TaskMigratedException;
import org.apache.kafka.streams.processor.internals.DefaultKafkaClientSupplier;

/**
 * Kafka Streams' own clients, except that a thread whose commit fails leaves the group and joins it
 * again, with a new producer. Kafka Streams 4.4.0 would stop the scorer.
 *
 * <p>The thread does the same when Kafka Streams has rebuilt its tasks. It does that after a crash,
 * and after a timeout, though nothing the scorer sends times out ({@link ScorerStreams#config}).
 * Kafka Streams would ask for a rebalance, and a rebuilt task that the rebalance replaces before it
 * has started doesn't go back to the last commit, so payments it had read are never decided.
 */
public final class RejoiningClients extends DefaultKafkaClientSupplier {

  /** What Kafka Streams calls it. A test forces this case, so a new name can't go unnoticed. */
  private static final String REBUILT = "Active tasks corrupted";

  /**
   * The one answer from a broker that is still loading its groups that stops Kafka's consumer. No
   * test forces it, so check this text when kafka-clients changes.
   */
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

  @Override
  public Producer<byte[], byte[]> getProducer(Map<String, Object> config) {
    return new KafkaProducer<>(config, new ByteArraySerializer(), new ByteArraySerializer()) {
      // Whatever goes wrong with a commit, the thread can start again from the last one. Kafka
      // Streams has it do that for a fenced producer, but stops at most other errors. After an
      // outage they only mean that Kafka has given up the transaction, or is about to.
      @Override
      public void commitTransaction() {
        try {
          super.commitTransaction();
        } catch (KafkaException e) {
          ProducerFencedException fenced = new ProducerFencedException("the commit failed: " + e);
          fenced.initCause(e);
          throw fenced;
        }
      }

      // Kafka's own close() waits until the broker answers, and the thread with it. The next producer
      // has the same transactional ID, so it ends whatever this one leaves open.
      @Override
      public void close() {
        close(Duration.ofSeconds(5));
      }
    };
  }
}
