package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.junit.jupiter.api.Assertions.assertTimeoutPreemptively;

import com.railguard.scorer.config.RejoiningClients;
import com.railguard.scorer.config.ScorerConfig;
import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.config.ScorerStreams;
import com.railguard.scorer.features.Backlog;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.ParityFixture;
import com.railguard.scorer.ingest.IngestResult;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.model.ModelHolder;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BiConsumer;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.admin.RecordsToDelete;
import org.apache.kafka.clients.admin.TransactionState;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.Producer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.errors.TimeoutException;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.KafkaClientSupplier;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.processor.internals.DefaultKafkaClientSupplier;
import org.awaitility.core.ConditionFactory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import org.junit.jupiter.params.provider.ValueSource;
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

  /** application.yml's defaults, as is the commit interval below (ADR-018). */
  private static final ScorerProperties.Reorder SHIPPED = new ScorerProperties.Reorder(100, 5);

  @Container
  static final KafkaContainer KAFKA =
      new KafkaContainer(
              DockerImageName.parse(KAFKA_IMAGE).asCompatibleSubstituteFor("apache/kafka"))
          // Same as compose: simulated 2027 event times are ahead of the wall clock (plan gap G5).
          .withEnv("KAFKA_LOG_MESSAGE_TIMESTAMP_AFTER_MAX_MS", "9223372036854775807");

  private static final List<Backlog> BACKLOGS = new ArrayList<>();

  @TempDir Path tmp;

  @AfterEach
  void closeBacklogs() {
    BACKLOGS.forEach(Backlog::close);
    BACKLOGS.clear();
  }

  private record Topics(
      String inbound, String decisions, String dlq, String hop1, String hop2, String shadow) {}

  private static Topics createTopics() throws Exception {
    return createTopics(3);
  }

  private static Topics createTopics(int partitions) throws Exception {
    String suffix = UUID.randomUUID().toString().substring(0, 8);
    Topics topics =
        new Topics(
            "inbound-" + suffix,
            "decisions-" + suffix,
            "dlq-" + suffix,
            "hop1-" + suffix,
            "hop2-" + suffix,
            "shadow-" + suffix);
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
      admin
          .createTopics(
              List.of(
                  new NewTopic(topics.inbound(), partitions, (short) 1),
                  // one partition, so a test reads decisions in the order they were made
                  new NewTopic(topics.decisions(), 1, (short) 1),
                  new NewTopic(topics.dlq(), 1, (short) 1),
                  new NewTopic(topics.hop1(), partitions, (short) 1),
                  new NewTopic(topics.hop2(), partitions, (short) 1),
                  new NewTopic(topics.shadow(), partitions, (short) 1)))
          .all()
          .get();
    }
    return topics;
  }

  private static ScorerStreams streams(Topics topics, String appId, Path stateDir)
      throws IOException {
    return streams(properties(topics, appId, stateDir, 1, SHIPPED));
  }

  private static ScorerStreams streams(ScorerProperties props) throws IOException {
    return new ScorerStreams(props, new SimpleMeterRegistry(), topology(props));
  }

  private static ScorerProperties properties(
      Topics topics, String appId, Path stateDir, int threads, ScorerProperties.Reorder reorder) {
    return new ScorerProperties(
        new ScorerProperties.Kafka(KAFKA.getBootstrapServers()),
        new ScorerProperties.Topics(
            topics.inbound(),
            topics.decisions(),
            topics.dlq(),
            topics.hop1(),
            topics.hop2(),
            topics.shadow(),
            "models.lifecycle.v1"),
        Duration.ofDays(7),
        new ScorerProperties.Streams(true, appId, threads, 5, stateDir.toString(), 500),
        new ScorerProperties.Model(
            Duration.ofSeconds(30), false, Duration.ofSeconds(30), 6, Duration.ofSeconds(1)),
        new ScorerProperties.Registry("http://unused:8081", "fraud_gbm", Duration.ofSeconds(10)),
        reorder);
  }

  private static Topology topology(ScorerProperties props) throws IOException {
    Backlog backlog = new Backlog(props);
    BACKLOGS.add(backlog);
    return ScorerConfig.topology(
        props,
        IngestService.fromClasspath(),
        ScorerTopologyTest.rules(),
        new SimpleMeterRegistry(),
        new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1)),
        backlog);
  }

  /** Two ways a commit can fail after an outage. */
  enum Commit {
    TIMES_OUT,
    /** Kafka has already aborted the transaction, because it was open for too long. */
    COMES_TOO_LATE
  }

  /**
   * The scorer's Kafka clients, whose next commit fails when told to. The poll after a request to
   * rebalance lasts until that is over, as on a busy machine.
   */
  private static final class CommitFails extends DefaultKafkaClientSupplier {
    final AtomicBoolean next = new AtomicBoolean();
    private final Commit how;
    private final KafkaClientSupplier shipped;

    CommitFails(Commit how, Properties config) {
      this.how = how;
      shipped = new StreamsConfig(config).getKafkaClientSupplier();
    }

    @Override
    @SuppressWarnings("unchecked")
    public Consumer<byte[], byte[]> getConsumer(Map<String, Object> config) {
      AtomicBoolean rebalancing = new AtomicBoolean();
      return before(
          Consumer.class,
          shipped.getConsumer(config),
          (method, args) -> {
            if (method.equals("enforceRebalance")) {
              rebalancing.set(true);
            } else if (method.equals("poll") && rebalancing.getAndSet(false)) {
              args[0] = Duration.ofSeconds(1);
            }
          });
    }

    @Override
    @SuppressWarnings("unchecked")
    public Producer<byte[], byte[]> getProducer(Map<String, Object> config) {
      String id = (String) config.get(ProducerConfig.TRANSACTIONAL_ID_CONFIG);
      return before(
          Producer.class,
          shipped.getProducer(config),
          (method, args) -> {
            if (method.equals("commitTransaction") && next.compareAndSet(true, false)) {
              if (how == Commit.TIMES_OUT) {
                throw new TimeoutException("the commit timed out");
              }
              awaitAbort(id);
            }
          });
    }

    private static void awaitAbort(String id) {
      try (Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
        await()
            .atMost(Duration.ofSeconds(30)) // Kafka looks for such transactions every 10 s
            .until(() ->
                admin.describeTransactions(List.of(id)).description(id).get().state()
                    == TransactionState.COMPLETE_ABORT);
      }
    }

    /** The client, with something to do before each call. */
    private static <T> T before(Class<T> type, T client, BiConsumer<String, Object[]> first) {
      return type.cast(
          Proxy.newProxyInstance(
              type.getClassLoader(),
              new Class<?>[] {type},
              (proxy, method, args) -> {
                first.accept(method.getName(), args);
                try {
                  return method.invoke(client, args);
                } catch (InvocationTargetException e) {
                  throw e.getCause();
                }
              }));
    }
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

  /**
   * Review Focus 3: features stay exact after a restart partway through (days 1 to 20, then the
   * rest), from local state and from changelogs alone. One partition, so parity must be exact.
   */
  @ParameterizedTest(name = "keep local state: {0}")
  @ValueSource(booleans = {true, false})
  void featuresStayExactAcrossARestart(boolean keepLocalState) throws Exception {
    Topics topics = createTopics(1);
    String appId = "it-features-" + UUID.randomUUID();
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    long day = 86_400_000L;
    long cut = cases.get(0).eventMs() / day * day + 20 * day;
    int split = (int) cases.stream().filter(c -> c.eventMs() < cut).count();
    Path state = tmp.resolve("state");
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      ScorerStreams before = streams(topics, appId, state);
      before.start();
      send(producer, topics.inbound(), cases.subList(0, split));
      await().atMost(Duration.ofMinutes(3)).until(() -> decisions.poll() >= split);
      before.stop();
      if (!keepLocalState) {
        try (var files = Files.walk(state)) {
          files.sorted(java.util.Comparator.reverseOrder()).forEach(f -> f.toFile().delete());
        }
      }
      ScorerStreams after = streams(topics, appId, state);
      after.start();
      try {
        send(producer, topics.inbound(), cases.subList(split, cases.size()));
        await().atMost(Duration.ofMinutes(3)).until(() -> decisions.poll() >= cases.size());
      } finally {
        after.stop();
      }
      List<ParityFixture.Case> rest = cases.subList(split, cases.size());
      assertThat(split).isGreaterThan(1_000);
      assertThat(rest).hasSizeGreaterThan(500);
      assertExact(rest, features(decisions));
    }
  }

  /** Kafka's own close() would wait until the broker answers, and the scorer's thread with it. */
  @Test
  void closingAProducerGivesUpOnASilentBroker() throws Exception {
    Producer<byte[], byte[]> producer =
        new RejoiningClients()
            .getProducer(
                Map.of(
                    ProducerConfig.BOOTSTRAP_SERVERS_CONFIG,
                    KAFKA.getBootstrapServers(),
                    ProducerConfig.TRANSACTIONAL_ID_CONFIG,
                    "it-close-" + UUID.randomUUID()));
    producer.initTransactions();
    producer.beginTransaction();
    producer.send(new ProducerRecord<>(createTopics(1).decisions(), new byte[1])).get();
    KAFKA.getDockerClient().pauseContainerCmd(KAFKA.getContainerId()).exec();
    try {
      assertTimeoutPreemptively(Duration.ofSeconds(20), () -> producer.close());
    } finally {
      KAFKA.getDockerClient().unpauseContainerCmd(KAFKA.getContainerId()).exec();
    }
  }

  /**
   * When a commit fails, the thread's tasks start again from the last one. No payment they had read
   * may be lost or decided twice, and the features must stay exact.
   */
  @ParameterizedTest
  @EnumSource(Commit.class)
  void aCommitThatFailsChangesNothing(Commit how) throws Exception {
    Topics topics = createTopics(1);
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    int half = cases.size() / 2;
    ScorerProperties props =
        properties(topics, "it-commit-" + UUID.randomUUID(), tmp.resolve("state"), 1, SHIPPED);
    CommitFails clients = new CommitFails(how, ScorerStreams.config(props));
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions());
        KafkaStreams scorer =
            new KafkaStreams(topology(props), ScorerStreams.config(props), clients)) {
      ConditionFactory soon =
          await()
              .atMost(Duration.ofMinutes(2))
              .failFast("the scorer died", () -> scorer.state() == KafkaStreams.State.ERROR);
      scorer.start();
      send(producer, topics.inbound(), cases.subList(0, half));
      soon.until(() -> decisions.poll() >= half);
      send(producer, topics.inbound(), cases.subList(half, cases.size()));
      soon.until(() -> decisions.poll() >= half + 200); // the scorer has read far more than that
      clients.next.set(true);
      soon.until(() -> decisions.poll() >= cases.size());
      assertThat(clients.next).isFalse();
      Thread.sleep(2_000); // a second decision for a payment would arrive by now
      assertThat(decisions.poll()).isEqualTo(cases.size());
      assertExact(cases, features(decisions));
    }
  }

  /**
   * Three partitions and three threads: payments reach each hop from three tasks at once. With a
   * grace of ten minutes, only the tasks' progress reports can release them, and the features must
   * be exact. The last few payments, which some partition never passes, stay waiting.
   */
  @Test
  void featuresAreExactAcrossPartitionsWithoutWaitingForTheGrace() throws Exception {
    Topics topics = createTopics();
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    ScorerStreams scorer =
        streams(
            properties(
                topics,
                "it-progress-" + UUID.randomUUID(),
                tmp.resolve("state"),
                3,
                new ScorerProperties.Reorder(600_000, 10)));
    Map<String, double[]> byUetr;
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      scorer.start();
      send(producer, topics.inbound(), cases);
      int most = cases.size() * 95 / 100;
      await().atMost(Duration.ofMinutes(2)).until(() -> decisions.poll() >= most);
      byUetr = features(decisions);
    } finally {
      scorer.stop();
    }
    assertExact(cases.stream().filter(c -> byUetr.containsKey(c.uetr())).toList(), byUetr);
  }

  /**
   * Payments queued while the scorer was down. Its tasks start one by one, each at its own pace, so
   * a task that has sent nothing yet may only be late: no hop may give up on it after the grace.
   */
  @Test
  void featuresAreExactForWhatQueuedWhileItWasDown() throws Exception {
    Topics topics = createTopics(6);
    String appId = "it-queued-" + UUID.randomUUID();
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    int half = cases.size() / 2;
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      ScorerStreams before = streams(properties(topics, appId, tmp.resolve("before"), 3, SHIPPED));
      before.start();
      send(producer, topics.inbound(), cases.subList(0, half));
      await().atMost(Duration.ofMinutes(2)).until(() -> decisions.poll() >= half);
      before.stop();
      send(producer, topics.inbound(), cases.subList(half, cases.size()));
      ScorerStreams after =
          streams(
              properties(
                  topics,
                  appId,
                  tmp.resolve("after"),
                  3,
                  SHIPPED)); // no local state, as after a crash
      after.start();
      try {
        await().atMost(Duration.ofMinutes(2)).until(() -> decisions.poll() >= cases.size());
      } finally {
        after.stop();
      }
      assertExact(cases, features(decisions));
    }
  }

  /**
   * A stop can leave a payment at hop 1 and a later one of the same account at hop 2. Both have
   * waited long enough by the time the tasks start again, but the later one still has to wait.
   */
  @Test
  void hop2WaitsForWhatHop1StillHasAfterARestart() throws Exception {
    Topics topics = createTopics();
    String appId = "it-inside-" + UUID.randomUUID();
    Path state = tmp.resolve("state");
    String earlier = UUID.randomUUID().toString();
    byte[] later =
        new String(payment(UUID.randomUUID().toString()), StandardCharsets.UTF_8)
            .replace("08:15:02.120Z", "08:16:02.120Z")
            .getBytes(StandardCharsets.UTF_8);
    PaymentEvent passedOn = ((IngestResult.Ok) IngestService.fromClasspath().ingest(later)).event();
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      ScorerProperties holding =
          properties(topics, appId, state, 3, new ScorerProperties.Reorder(600_000, 10));
      ScorerStreams before = streams(holding);
      before.start();
      String debtor = passedOn.debtorAccount();
      producer.send(record(topics.inbound(), debtor, payment(earlier))).get();
      HopMessage atHop2 = HopMessage.payment(passedOn).withCreditorFeatures(new double[5]);
      producer
          .send(record(topics.hop2(), debtor, HopMessage.SERDE.serializer().serialize("", atHop2)))
          .get();
      long sent = System.currentTimeMillis();
      try (Backlog backlog = new Backlog(holding)) {
        await().atMost(Duration.ofMinutes(1)).until(() -> backlog.readUntil() >= sent);
      }
      before.stop();
      assertThat(decisions.poll()).isZero();
      ScorerStreams after = streams(properties(topics, appId, state, 3, SHIPPED));
      after.start();
      try {
        await().atMost(Duration.ofMinutes(1)).until(() -> decisions.poll() >= 2);
      } finally {
        after.stop();
      }
      assertThat(decisions.records)
          .extracting(ConsumerRecord::key)
          .containsExactly(earlier, passedOn.uetr());
    }
  }

  /**
   * As in a rolling update: a second scorer joins while payments flow, then the first one leaves.
   */
  @Test
  void featuresAreExactWhileTasksMoveToAnotherScorer() throws Exception {
    Topics topics = createTopics();
    String appId = "it-move-" + UUID.randomUUID();
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    ScorerStreams first = streams(topics, appId, tmp.resolve("first"));
    ScorerStreams second = streams(topics, appId, tmp.resolve("second"));
    int step = cases.size() / 60;
    first.start();
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      for (int i = 0; i < cases.size(); i += step) {
        if (i == 20 * step) {
          second.start();
        } else if (i == 40 * step) {
          await()
              .atMost(Duration.ofMinutes(1))
              .until(() -> second.state() == KafkaStreams.State.RUNNING);
          first.stop();
        }
        send(producer, topics.inbound(), cases.subList(i, Math.min(i + step, cases.size())));
        decisions.poll(); // spreads the payments over about 12 s
      }
      await().atMost(Duration.ofMinutes(2)).until(() -> decisions.poll() >= cases.size());
      assertThat(decisions.records).hasSameSizeAs(cases);
      assertExact(cases, features(decisions));
    } finally {
      first.stop();
      second.stop();
    }
  }

  @Test
  void theBrokerIsAskedWhatIsUnreadOnlyWhileAHopWaits() throws Exception {
    try (Backlog backlog = new Backlog(properties(createTopics(), "idle", tmp, 1, SHIPPED))) {
      long before = System.currentTimeMillis();
      await().until(() -> backlog.readUntil() >= before);
      Thread.sleep(1_000); // no hop asks
      long after = System.currentTimeMillis();
      assertThat(backlog.readUntil()).isLessThan(after - 500);
      await().until(() -> backlog.readUntil() >= after);
    }
  }

  /** An error isn't an answer, and it isn't the end of asking either. */
  @Test
  void theBrokerIsAskedAgainAfterAnError() throws Exception {
    Topics topics = createTopics();
    ScorerProperties props = properties(topics, "error", tmp, 1, SHIPPED);
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()));
        Backlog backlog = new Backlog(props)) {
      admin.deleteTopics(List.of(topics.hop2())).all().get();
      // A look that still sees the topic is retried inside the client and never gets an error.
      await().until(() -> !admin.listTopics().names().get().contains(topics.hop2()));
      await()
          .during(Duration.ofSeconds(1))
          .atMost(Duration.ofSeconds(10))
          .until(() -> backlog.readUntil() == Long.MIN_VALUE);
      admin.createTopics(List.of(new NewTopic(topics.hop2(), 3, (short) 1))).all().get();
      long now = System.currentTimeMillis();
      await().until(() -> backlog.readUntil() >= now);
    }
  }

  /** Kafka may delete a payment before the scorer has read it. Nothing can wait for it then. */
  @Test
  void whatExpiredUnreadHoldsNothingUp() throws Exception {
    Topics topics = createTopics();
    ScorerProperties props = properties(topics, "expired-" + UUID.randomUUID(), tmp, 1, SHIPPED);
    TopicPartition partition = new TopicPartition(topics.inbound(), 0);
    try (KafkaProducer<String, byte[]> producer = producer();
        Admin admin = Admin.create(Map.of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
      producer.send(new ProducerRecord<>(topics.inbound(), 0, "k", new byte[1])).get();
      admin
          .alterConsumerGroupOffsets(
              props.streams().applicationId(), Map.of(partition, new OffsetAndMetadata(0)))
          .all()
          .get();
      admin.deleteRecords(Map.of(partition, RecordsToDelete.beforeOffset(1))).all().get();
      long now = System.currentTimeMillis();
      try (Backlog backlog = new Backlog(props)) {
        await().until(() -> backlog.readUntil() >= now);
      }
    }
  }

  /**
   * A crash leaves records at the end of a partition that no consumer will ever see. They aren't
   * unread payments, so the next payment must not wait for them.
   */
  @Test
  void whatACrashLeftBehindHoldsNothingUp() throws Exception {
    Topics topics = createTopics(6);
    String appId = "it-aborted-" + UUID.randomUUID();
    Path state = tmp.resolve("state");
    try (KafkaProducer<String, byte[]> producer = producer();
        Reader decisions = new Reader(topics.decisions())) {
      ScorerStreams before = streams(properties(topics, appId, state, 3, SHIPPED));
      before.start();
      String first = UUID.randomUUID().toString();
      producer.send(record(topics.inbound(), "CA-905-000000012345", payment(first))).get();
      await().atMost(Duration.ofSeconds(60)).until(() -> decisions.poll() >= 1);
      before.stop();
      abortedTransaction(topics.hop1(), topics.hop2());
      ScorerStreams after = streams(properties(topics, appId, state, 3, SHIPPED));
      after.start();
      try {
        await()
            .atMost(Duration.ofSeconds(60))
            .until(() -> after.state() == KafkaStreams.State.RUNNING);
        String second = UUID.randomUUID().toString();
        producer.send(record(topics.inbound(), "CA-905-000000012345", payment(second))).get();
        await().atMost(Duration.ofSeconds(20)).until(() -> decisions.poll() >= 2);
      } finally {
        after.stop();
      }
    }
  }

  /** Leaves an aborted record in each of the topics' six partitions. */
  private static void abortedTransaction(String... topics) throws Exception {
    Properties p = new Properties();
    p.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers());
    p.put(ProducerConfig.TRANSACTIONAL_ID_CONFIG, "crashed-" + UUID.randomUUID());
    try (KafkaProducer<String, byte[]> crashed =
        new KafkaProducer<>(p, new StringSerializer(), new ByteArraySerializer())) {
      crashed.initTransactions();
      crashed.beginTransaction();
      for (String topic : topics) {
        for (int partition = 0; partition < 6; partition++) {
          crashed.send(new ProducerRecord<>(topic, partition, "never seen", new byte[1])).get();
        }
      }
      crashed.abortTransaction();
    }
  }

  private static Map<String, double[]> features(Reader decisions) {
    Map<String, double[]> byUetr = new HashMap<>();
    for (ConsumerRecord<String, byte[]> r : decisions.records) {
      byUetr.put(r.key(), OnlineReferenceParityTest.features(MAPPER.readTree(r.value())));
    }
    return byUetr;
  }

  private static void assertExact(List<ParityFixture.Case> cases, Map<String, double[]> byUetr) {
    List<double[]> actual = cases.stream().map(c -> byUetr.get(c.uetr())).toList();
    ParityFixture.Report report =
        ParityFixture.compare(FeatureSpec.load(), cases, actual, OnlineReferenceParityTest.ALL);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }

  private static void send(
      KafkaProducer<String, byte[]> producer, String topic, List<ParityFixture.Case> cases)
      throws Exception {
    List<java.util.concurrent.Future<?>> sent = new ArrayList<>();
    for (ParityFixture.Case c : cases) {
      sent.add(
          producer.send(new ProducerRecord<>(topic, null, c.eventMs(), c.key(), c.xmlBytes())));
    }
    for (java.util.concurrent.Future<?> f : sent) {
      f.get();
    }
  }
}
