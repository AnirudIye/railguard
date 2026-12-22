package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;

import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.ingest.ErrorCode;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.rules.RuleSet;
import io.micrometer.core.instrument.Timer;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.test.TestRecord;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** The scorer topology on one partition, driven by the golden pacs.008 samples (spec 9.3). */
class ScorerTopologyTest {

  static final JsonMapper MAPPER = JsonMapper.builder().build();
  static final long WALL_CLOCK = 1_798_963_000_777L;
  static final long DAY_MS = Duration.ofDays(1).toMillis();

  @TempDir Path stateDir;
  private TopologyTestDriver driver;
  private TestInputTopic<String, byte[]> inbound;
  private TestOutputTopic<String, byte[]> decisions;
  private TestOutputTopic<String, byte[]> dlq;
  private final PrometheusMeterRegistry meters =
      new PrometheusMeterRegistry(PrometheusConfig.DEFAULT); // honours percentile histograms

  static ScorerProperties properties() {
    return properties(0);
  }

  /** reorderGraceMs 0 processes each record at once; above 0 the hops buffer it that long. */
  static ScorerProperties properties(long reorderGraceMs) {
    return new ScorerProperties(
        new ScorerProperties.Kafka("unused:9092"),
        new ScorerProperties.Topics(
            "payments.inbound.v1",
            "payments.decisions.v1",
            "payments.dlq.v1",
            "scorer.hop1.v1",
            "scorer.hop2.v1",
            "payments.shadow.v1",
            "models.lifecycle.v1"),
        Duration.ofDays(7),
        new ScorerProperties.Streams(true, "railguard-scorer", 1, 100, "unused", 500),
        new ScorerProperties.Model(
            Duration.ofSeconds(30), false, Duration.ofSeconds(30), 6, Duration.ofSeconds(1)),
        new ScorerProperties.Registry("http://unused:8081", "fraud_gbm", Duration.ofSeconds(10)),
        new ScorerProperties.Reorder(reorderGraceMs, 10));
  }

  static RuleSet rules() throws IOException {
    try (InputStream in =
        ScorerTopologyTest.class.getResourceAsStream("/contracts/rules/rules.v1.yaml")) {
      return RuleSet.load(in);
    }
  }

  static byte[] sample(String name) throws IOException {
    try (InputStream in =
        ScorerTopologyTest.class.getResourceAsStream("/contracts/samples/pacs008/" + name)) {
      return in.readAllBytes();
    }
  }

  static long eventMs(String createdAt) {
    return Instant.parse(createdAt).toEpochMilli();
  }

  static Schema schema(String name) {
    InputStream in =
        ScorerTopologyTest.class.getResourceAsStream(
            "/contracts/schemas/" + name + ".v1.schema.json");
    return SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12).getSchema(in);
  }

  @BeforeEach
  void startDriver() throws IOException {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-test");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                properties(),
                IngestService.fromClasspath(),
                rules(),
                () -> WALL_CLOCK,
                meters,
                new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1))),
            config);
    inbound =
        driver.createInputTopic(
            "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
    decisions =
        driver.createOutputTopic(
            "payments.decisions.v1", new StringDeserializer(), new ByteArrayDeserializer());
    dlq =
        driver.createOutputTopic(
            "payments.dlq.v1", new StringDeserializer(), new ByteArrayDeserializer());
  }

  @AfterEach
  void closeDriver() {
    driver.close();
  }

  private void send(String key, String sample, long timestampMs) throws IOException {
    send(key, sample(sample), timestampMs);
  }

  private void send(String key, byte[] xml, long timestampMs) {
    RecordHeaders headers = new RecordHeaders();
    headers.add("rg-sent-at", "1798963000700".getBytes(StandardCharsets.UTF_8));
    headers.add("rg-run-id", "unit".getBytes(StandardCharsets.UTF_8));
    inbound.pipeInput(new TestRecord<>(key, xml, headers, timestampMs));
  }

  private static String header(TestRecord<String, byte[]> record, String name) {
    return new String(record.headers().lastHeader(name).value(), StandardCharsets.UTF_8);
  }

  @Test
  void firstPaymentOfANewAccountIsHeldAsYoungWithFeaturesAndHeaders() throws IOException {
    // A cold scorer sees a brand-new account: R003 holds its $1,250 (gap G1's warm-up).
    send("CA-905-000000012345", "valid-01.xml", eventMs("2027-01-04T08:15:02.120Z"));
    TestRecord<String, byte[]> out = decisions.readRecord();
    JsonNode d = MAPPER.readTree(out.value());
    assertThat(out.key()).isEqualTo("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f");
    assertThat(d.get("decision").asString()).isEqualTo("HOLD");
    assertThat(d.get("rules_fired").get(0).asString()).isEqualTo("R003");
    assertThat(d.get("reasons").get(0).asString()).isEqualTo("YOUNG_ACCOUNT");
    assertThat(d.get("features").size()).isEqualTo(25);
    assertThat(d.get("feature_spec_version").asString()).isEqualTo("v1");
    assertThat(d.get("mode").asString()).isEqualTo("RULES_ONLY");
    assertThat(d.get("amount_cents").asLong()).isEqualTo(125_000L);
    assertThat(d.get("decided_at_wall").asLong()).isEqualTo(WALL_CLOCK);
    assertThat(schema("decision").validate(d)).isEmpty();
    assertThat(header(out, "rg-sent-at")).isEqualTo("1798963000700");
    assertThat(header(out, "rg-run-id")).isEqualTo("unit");
    assertThat(decisions.isEmpty()).isTrue();
    assertThat(dlq.isEmpty()).isTrue();
  }

  @Test
  void largePaymentFromANewAccountFiresEveryRuleThatApplies() throws IOException {
    send("CA-903-000000000303", "valid-03.xml", eventMs("2027-01-04T19:45:10.001Z"));
    JsonNode d = MAPPER.readTree(decisions.readValue());
    assertThat(d.get("decision").asString()).isEqualTo("HOLD");
    assertThat(d.get("rules_fired").valueStream().map(JsonNode::asString))
        .containsExactly("R001", "R003", "R005"); // new payee and $12,500; new account; fail-safe
    assertThat(d.get("reasons").valueStream().map(JsonNode::asString))
        .containsExactly("NEW_PAYEE_HIGH_AMOUNT", "YOUNG_ACCOUNT", "FAIL_SAFE_REVIEW");
  }

  /** A $10 payment, a $1,250 one and a $3,000 one from one account: ALLOW, ALLOW, HOLD (R005). */
  private void sendWarmSmallAndThreeThousand() throws IOException {
    String warm =
        new String(sample("valid-01.xml"), StandardCharsets.UTF_8)
            .replace("2027-01-04T08:15:02.120Z", "2027-01-01T08:15:02.120Z")
            .replace(">1250.00<", ">10.00<")
            .replace(
                "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e71");
    send(
        "CA-905-000000012345",
        warm.getBytes(StandardCharsets.UTF_8),
        eventMs("2027-01-01T08:15:02.120Z"));
    long t = eventMs("2027-01-04T08:15:02.120Z");
    send("CA-905-000000012345", "valid-01.xml", t);
    String xml = new String(sample("valid-01.xml"), StandardCharsets.UTF_8);
    send(
        "CA-905-000000012345",
        xml.replace(">1250.00<", ">3000.00<")
            .replace("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e70")
            .getBytes(StandardCharsets.UTF_8),
        t + 1);
  }

  @Test
  void countsDecisionsByOutcomeAndMode() throws IOException {
    sendWarmSmallAndThreeThousand();
    assertThat(
            meters
                .get("railguard_decisions")
                .tags("outcome", "HOLD", "mode", "RULES_ONLY")
                .counter()
                .count())
        .isEqualTo(1);
    assertThat(
            meters
                .get("railguard_decisions")
                .tags("outcome", "ALLOW", "mode", "RULES_ONLY")
                .counter()
                .count())
        .isEqualTo(2);
  }

  @Test
  void timesTheDecideStageFromOneMicrosecond() throws IOException {
    sendWarmSmallAndThreeThousand();
    Timer decide = meters.get("railguard_stage").tag("stage", "decide").timer();
    assertThat(decide.count()).isEqualTo(3);
    assertThat(decide.takeSnapshot().histogramCounts()[0].bucket(TimeUnit.NANOSECONDS))
        .isLessThanOrEqualTo(1_000.0);
  }

  private static String withUetr(int n) throws IOException {
    return new String(sample("valid-01.xml"), StandardCharsets.UTF_8)
        .replace("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5f0" + n);
  }

  @Test
  void timesEachEvictionScanAndReportsTheEntriesKept() throws IOException {
    long t0 = eventMs("2027-01-04T08:15:02.120Z");
    for (int n = 0; n < 5; n++) {
      send(
          "CA-905-000000012345",
          withUetr(n).getBytes(StandardCharsets.UTF_8),
          n < 2 ? t0 : t0 + DAY_MS);
    }
    // A duplicate eight days on moves stream time past the retention of the first two.
    send("CA-905-000000012345", withUetr(4).getBytes(StandardCharsets.UTF_8), t0 + 8 * DAY_MS);
    assertThat(meters.get("railguard_dedupe_eviction").timer().count()).isGreaterThanOrEqualTo(1);
    assertThat(meters.get("railguard_dedupe_entries").gauge().value()).isEqualTo(3);
  }

  @Test
  void scansForExpiredEntriesOnceASimulatedDay() throws IOException {
    long midnight = eventMs("2027-01-04T00:00:00.000Z");
    for (int hour = 0; hour < 48; hour++) {
      send("CA-905-000000012345", "valid-01.xml", midnight + hour * DAY_MS / 24);
    }
    assertThat(meters.get("railguard_dedupe_eviction").timer().count()).isEqualTo(2);
  }

  @Test
  void rulesOnlyModeHoldsFromThreeThousandDollars() throws IOException {
    // Warm the account first (a $10 payment 3 days earlier), so only R005 is left to fire.
    String warm =
        new String(sample("valid-01.xml"), StandardCharsets.UTF_8)
            .replace("2027-01-04T08:15:02.120Z", "2027-01-01T08:15:02.120Z")
            .replace(">1250.00<", ">10.00<")
            .replace(
                "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e71");
    send(
        "CA-905-000000012345",
        warm.getBytes(StandardCharsets.UTF_8),
        eventMs("2027-01-01T08:15:02.120Z"));
    assertThat(MAPPER.readTree(decisions.readValue()).get("decision").asString())
        .isEqualTo("ALLOW");
    long t = eventMs("2027-01-04T08:15:02.120Z");
    send("CA-905-000000012345", "valid-01.xml", t); // $1,250.00
    JsonNode allowed = MAPPER.readTree(decisions.readValue());
    assertThat(allowed.get("decision").asString()).isEqualTo("ALLOW");

    String xml = new String(sample("valid-01.xml"), StandardCharsets.UTF_8);
    String threeThousand =
        xml.replace(">1250.00<", ">3000.00<")
            .replace(
                "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e70");
    assertThat(threeThousand).contains(">3000.00<").contains("4a5e70");
    send("CA-905-000000012345", threeThousand.getBytes(StandardCharsets.UTF_8), t + 1);
    JsonNode held = MAPPER.readTree(decisions.readValue());
    assertThat(held.get("decision").asString()).isEqualTo("HOLD");
    assertThat(held.get("rules_fired").get(0).asString()).isEqualTo("R005");
    assertThat(held.get("reasons").get(0).asString()).isEqualTo("FAIL_SAFE_REVIEW");
    assertThat(schema("decision").validate(held)).isEmpty();
  }

  @Test
  void duplicateUetrProducesNoSecondDecision() throws IOException {
    send("CA-905-000000012345", "valid-01.xml", eventMs("2027-01-04T08:15:02.120Z"));
    send(
        "CA-905-000000012345",
        "duplicate-uetr-of-valid-01.xml",
        eventMs("2027-01-04T08:15:03.500Z"));
    send("CA-905-000000012345", "valid-01.xml", eventMs("2027-01-04T08:15:02.120Z"));
    assertThat(decisions.readValuesToList()).hasSize(1);
    assertThat(meters.counter("railguard_duplicates_dropped").count()).isEqualTo(2.0);
  }

  @Test
  void registersEveryDlqCodeAtZeroBeforeAnyRecord() {
    // A series Prometheus first sees at 1 never shows that first record in rate().
    for (ErrorCode code : ErrorCode.values()) {
      assertThat(meters.get("railguard_dlq_records").tag("code", code.name()).counter().count())
          .as(code.name())
          .isZero();
    }
  }

  @Test
  void everyDlqGoldenSampleLandsOnDlqWithItsCode() throws IOException {
    JsonNode expected;
    try (InputStream in =
        ScorerTopologyTest.class.getResourceAsStream("/contracts/samples/pacs008/expected.json")) {
      expected = MAPPER.readTree(in);
    }
    List<Map.Entry<String, JsonNode>> bad =
        expected.properties().stream()
            .filter(e -> "DLQ".equals(e.getValue().get("outcome").asString()))
            .toList();
    for (Map.Entry<String, JsonNode> entry : bad) {
      send("unknown", entry.getKey(), eventMs("2027-01-04T09:00:00.000Z"));
    }
    List<TestRecord<String, byte[]>> out = dlq.readRecordsToList();
    assertThat(out).hasSize(bad.size());
    Schema dlqSchema = schema("dlq_record");
    for (int i = 0; i < bad.size(); i++) {
      JsonNode record = MAPPER.readTree(out.get(i).value());
      assertThat(record.get("error_code").asString())
          .as(bad.get(i).getKey())
          .isEqualTo(bad.get(i).getValue().get("error_code").asString());
      assertThat(record.get("kafka_partition").asInt()).isZero();
      assertThat(record.get("kafka_offset").asLong()).isEqualTo(i);
      assertThat(out.get(i).key()).isEqualTo("unknown");
      assertThat(header(out.get(i), "rg-run-id")).isEqualTo("unit");
      assertThat(dlqSchema.validate(record)).as(bad.get(i).getKey()).isEmpty();
    }
    assertThat(decisions.isEmpty()).isTrue();
  }

  @Test
  void dedupeEntryExpiresAfterRetention() throws IOException {
    long t0 = eventMs("2027-01-04T08:15:02.120Z");
    send("CA-905-000000012345", "valid-01.xml", t0);
    send("CA-901-000000000001", "valid-02.xml", t0 + 8 * DAY_MS); // moves stream time 8 days on
    send("CA-905-000000012345", "valid-01.xml", t0 + 8 * DAY_MS + 1);
    assertThat(decisions.readKeyValuesToList())
        .extracting(kv -> kv.key)
        .containsExactly(
            "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
            "3c6b1d2e-9f4a-4b7c-8d1e-2f3a4b5c6d7e",
            "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f");
  }

  @Test
  void dedupeEntryIsKeptWithinRetention() throws IOException {
    long t0 = eventMs("2027-01-04T08:15:02.120Z");
    send("CA-905-000000012345", "valid-01.xml", t0);
    send("CA-901-000000000001", "valid-02.xml", t0 + 6 * DAY_MS);
    send("CA-905-000000012345", "valid-01.xml", t0 + 6 * DAY_MS + 1);
    assertThat(decisions.readValuesToList()).hasSize(2);
  }

  @Test
  void decisionTimestampIsEventTime() throws IOException {
    long t = eventMs("2027-01-04T08:15:02.120Z");
    send("CA-905-000000012345", "valid-01.xml", t);
    assertThat(decisions.readRecord().timestamp()).isEqualTo(t);
  }

  @Test
  void stateDirectoryIsUsedForThePersistentDedupeStore() throws IOException {
    send("CA-905-000000012345", "valid-01.xml", eventMs("2027-01-04T08:15:02.120Z"));
    try (var files = Files.walk(stateDir)) {
      assertThat(files.anyMatch(p -> p.toString().contains("uetr-seen"))).isTrue();
    }
  }
}
