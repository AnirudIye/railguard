package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.config.ScorerStreams;
import com.railguard.scorer.ingest.IngestService;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.kafka.KafkaContainer;
import org.testcontainers.utility.DockerImageName;
import tools.jackson.databind.json.JsonMapper;

/** The scorer against a real broker with exactly-once on (spec 13.1 integration layer). */
@Testcontainers
class ScorerKafkaIntegrationTest {

  private static final String KAFKA_IMAGE =
      "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f";
  private static final JsonMapper MAPPER = JsonMapper.builder().build();

  @Container
  static final KafkaContainer KAFKA =
      new KafkaContainer(
              DockerImageName.parse(KAFKA_IMAGE).asCompatibleSubstituteFor("apache/kafka"))
          // Same as compose: simulated 2027 event times are ahead of the wall clock (plan gap G5).
          .withEnv("KAFKA_LOG_MESSAGE_TIMESTAMP_AFTER_MAX_MS", "9223372036854775807");

  @TempDir Path tmp;

  private record Topics(String inbound, String decisions, String dlq, String hop1, String hop2) {}

  private static Topics createTopics() throws Exception {
    String suffix = UUID.randomUUID().toString().substring(0, 8);
    Topics topics =
        new Topics(
            "inbound-" + suffix,
            "decisions-" + suffix,
            "dlq-" + suffix,
            "hop1-" + suffix,
            "hop2-" + suffix);
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
      admin
          .createTopics(
              List.of(
                  new NewTopic(topics.inbound(), 3, (short) 1),
                  new NewTopic(topics.decisions(), 3, (short) 1),
                  new NewTopic(topics.dlq(), 1, (short) 1),
                  new NewTopic(topics.hop1(), 3, (short) 1),
                  new NewTopic(topics.hop2(), 3, (short) 1)))
          .all()
          .get();
    }
    return topics;
  }

  private static ScorerStreams streams(Topics topics, String appId, Path stateDir)
      throws IOException {
    ScorerProperties props =
        new ScorerProperties(
            new ScorerProperties.Kafka(KAFKA.getBootstrapServers()),
            new ScorerProperties.Topics(
                topics.inbound(), topics.decisions(), topics.dlq(), topics.hop1(), topics.hop2()),
            Duration.ofDays(7),
            new ScorerProperties.Streams(true, appId, 1, 100, stateDir.toString()));
    return new ScorerStreams(
        props,
        ScorerTopology.build(
            props,
            IngestService.fromClasspath(),
            ScorerTopologyTest.rules(),
            System::currentTimeMillis,
            new SimpleMeterRegistry()));
  }

  private static KafkaProducer<String, byte[]> producer() {
    Properties p = new Properties();
    p.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers());
    p.put(ProducerConfig.ENABLE_IDEMPOTENCE_CONFIG, true);
    p.put(ProducerConfig.ACKS_CONFIG, "all");
    return new KafkaProducer<>(p, new StringSerializer(), new ByteArraySerializer());
  }

  /** Reads everything committed on a topic so far (read_committed). */
  private static final class Reader implements AutoCloseable {
    private final KafkaConsumer<String, byte[]> consumer;
    final List<ConsumerRecord<String, byte[]>> records = new ArrayList<>();

    Reader(String topic) {
      Properties p = new Properties();
      p.put(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers());
      p.put(ConsumerConfig.GROUP_ID_CONFIG, "reader-" + UUID.randomUUID());
      p.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
      p.put(ConsumerConfig.ISOLATION_LEVEL_CONFIG, "read_committed");
      consumer = new KafkaConsumer<>(p, new StringDeserializer(), new ByteArrayDeserializer());
      consumer.subscribe(List.of(topic));
    }

    int poll() {
      consumer.poll(Duration.ofMillis(200)).forEach(records::add);
      return records.size();
    }

    @Override
    public void close() {
      consumer.close();
    }
  }

  private static byte[] payment(String uetr) throws IOException {
    String xml =
        new String(ScorerTopologyTest.sample("valid-01.xml"), StandardCharsets.UTF_8)
            .replace("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", uetr);
    return xml.getBytes(StandardCharsets.UTF_8);
  }

  private static ProducerRecord<String, byte[]> record(String topic, String key, byte[] value) {
    long eventMs = Instant.parse("2027-01-04T08:15:02.120Z").toEpochMilli();
    return new ProducerRecord<>(topic, null, eventMs, key, value);
  }

  @Test
  void endToEndWithExactlyOnce() throws Exception {
    Topics topics = createTopics();
    List<String> uetrs = new ArrayList<>();
    try (KafkaProducer<String, byte[]> producer = producer()) {
      for (int i = 0; i < 50; i++) {
        String uetr = UUID.randomUUID().toString();
        uetrs.add(uetr);
        producer.send(record(topics.inbound(), "CA-905-000000012345", payment(uetr))).get();
      }
      for (int i = 0; i < 5; i++) {
        producer.send(record(topics.inbound(), "CA-905-000000012345", payment(uetrs.get(i)))).get();
      }
      for (String bad :
          List.of(
              "invalid-truncated.xml", "invalid-currency-usd.xml", "invalid-missing-uetr.xml")) {
        producer.send(record(topics.inbound(), "unknown", ScorerTopologyTest.sample(bad))).get();
      }
    }

    ScorerStreams scorer = streams(topics, "it-eos-" + UUID.randomUUID(), tmp.resolve("state"));
    scorer.start();
    try (Reader decisions = new Reader(topics.decisions());
        Reader dlq = new Reader(topics.dlq())) {
      await().atMost(Duration.ofSeconds(90)).until(() -> decisions.poll() >= 50 && dlq.poll() >= 3);
      Thread.sleep(3_000); // anything extra (a duplicate decision) would arrive by now
      decisions.poll();
      dlq.poll();
      assertThat(decisions.records).hasSize(50);
      assertThat(decisions.records.stream().map(ConsumerRecord::key).distinct())
          .containsExactlyInAnyOrderElementsOf(uetrs);
      assertThat(dlq.records)
          .extracting(r -> MAPPER.readTree(r.value()).get("error_code").asString())
          .containsExactlyInAnyOrder("PARSE_ERROR", "UNSUPPORTED_CURRENCY", "MISSING_UETR");
    } finally {
      scorer.stop();
    }
  }

  @Test
  void duplicateAfterRestartIsStillDroppedEvenWithEmptyLocalState() throws Exception {
    Topics topics = createTopics();
    String appId = "it-restart-" + UUID.randomUUID();
    String first = UUID.randomUUID().toString();
    String second = UUID.randomUUID().toString();
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      ScorerStreams before = streams(topics, appId, tmp.resolve("state-before"));
      before.start();
      producer.send(record(topics.inbound(), "CA-905-000000012345", payment(first))).get();
      await().atMost(Duration.ofSeconds(60)).until(() -> decisions.poll() >= 1);
      before.stop();

      // A new, empty state directory: the dedupe store must come back from its changelog.
      Path emptyState = Files.createDirectories(tmp.resolve("state-after"));
      ScorerStreams after = streams(topics, appId, emptyState);
      after.start();
      try {
        producer.send(record(topics.inbound(), "CA-905-000000012345", payment(first))).get();
        producer.send(record(topics.inbound(), "CA-905-000000012345", payment(second))).get();
        await().atMost(Duration.ofSeconds(90)).until(() -> decisions.poll() >= 2);
        Thread.sleep(3_000);
        decisions.poll();
        assertThat(decisions.records)
            .extracting(ConsumerRecord::key)
            .containsExactly(first, second);
      } finally {
        after.stop();
      }
    }
  }
}
