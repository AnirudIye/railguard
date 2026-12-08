package com.railguard.scorer.registry;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.kafka.KafkaContainer;
import org.testcontainers.utility.DockerImageName;

/** The listener against a real broker: its model's events trigger a sync, others don't. */
@Testcontainers
class LifecycleListenerIntegrationTest {

  private static final String KAFKA_IMAGE =
      "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f";

  @Container
  static final KafkaContainer KAFKA =
      new KafkaContainer(
          DockerImageName.parse(KAFKA_IMAGE).asCompatibleSubstituteFor("apache/kafka"));

  @Test
  void anEventForItsModelAfterStartTriggersOneSync() throws Exception {
    String topic = "lifecycle-" + UUID.randomUUID();
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
      admin.createTopics(List.of(new NewTopic(topic, 1, (short) 1))).all().get();
    }
    AtomicInteger syncs = new AtomicInteger();
    try (KafkaProducer<String, String> producer =
        new KafkaProducer<>(
            Map.of(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers()),
            new StringSerializer(),
            new StringSerializer())) {
      // Before start: the startup sync already covers it.
      producer.send(new ProducerRecord<>(topic, "fraud_gbm", "{}")).get();
      try (LifecycleListener listener =
          new LifecycleListener(
              KAFKA.getBootstrapServers(), topic, "fraud_gbm", syncs::incrementAndGet)) {
        listener.start();
        producer.send(new ProducerRecord<>(topic, "other_model", "{}")).get();
        producer.send(new ProducerRecord<>(topic, "fraud_gbm", "{}")).get();
        await().atMost(Duration.ofSeconds(5)).until(() -> syncs.get() >= 1);
        Thread.sleep(1000); // time for a second, wrong call to show up
        assertThat(syncs).hasValue(1);
      }
    }
  }
}
