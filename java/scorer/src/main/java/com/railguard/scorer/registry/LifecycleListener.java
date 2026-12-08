package com.railguard.scorer.registry;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.errors.TimeoutException;
import org.apache.kafka.common.errors.WakeupException;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Hears models.lifecycle.v1 and runs a sync for each event keyed with this scorer's model (plan D4:
 * the event only says "look again"). No consumer group, so every scorer hears every event; it
 * starts from the end because the startup sync has already looked. Syncs run on their own thread,
 * so a slow one never holds up polling.
 */
public final class LifecycleListener implements AutoCloseable {

  private static final Logger LOG = LoggerFactory.getLogger(LifecycleListener.class);

  private final KafkaConsumer<String, byte[]> consumer;
  private final TopicPartition partition;
  private final String modelName;
  private final Runnable onEvent;
  private final Thread poller = new Thread(this::poll, "lifecycle-listener");
  private final ExecutorService syncs =
      Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "lifecycle-sync");
        t.setDaemon(true);
        return t;
      });

  public LifecycleListener(String bootstrap, String topic, String modelName, Runnable onEvent) {
    this.consumer =
        new KafkaConsumer<>(
            Map.of(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap),
            new StringDeserializer(),
            new ByteArrayDeserializer());
    this.partition = new TopicPartition(topic, 0);
    this.modelName = modelName;
    this.onEvent = onEvent;
    poller.setDaemon(true);
  }

  public void start() {
    consumer.assign(List.of(partition));
    consumer.seekToEnd(List.of(partition));
    try {
      consumer.position(partition, Duration.ofSeconds(10)); // fix the end now, not at first poll
    } catch (TimeoutException e) {
      LOG.warn("{} has no end offset yet; listening from its end once it does", partition);
    }
    poller.start();
  }

  private void poll() {
    try {
      while (true) {
        for (ConsumerRecord<String, byte[]> r : consumer.poll(Duration.ofSeconds(1))) {
          if (modelName.equals(r.key())) {
            syncs.execute(onEvent);
          }
        }
      }
    } catch (WakeupException e) {
      // closing
    } catch (RuntimeException e) {
      LOG.error("lifecycle listener stopped; models still sync every scorer.model.retry", e);
    } finally {
      consumer.close();
    }
  }

  @Override
  public void close() throws InterruptedException {
    consumer.wakeup();
    poller.join(Duration.ofSeconds(10));
    syncs.shutdownNow();
  }
}
