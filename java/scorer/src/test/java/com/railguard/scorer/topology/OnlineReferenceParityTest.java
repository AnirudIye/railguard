package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.ParityFixture;
import com.railguard.scorer.features.StateSizes;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.ModelHolder;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.test.TestRecord;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Online features against the Python reference on one partition (spec 8.3, M4 plan D3): the
 * committed parity-small fixture goes through the whole topology as pacs.008 XML.
 */
class OnlineReferenceParityTest {

  static final FeatureSpec SPEC = FeatureSpec.load();
  static final JsonMapper JSON = JsonMapper.builder().build();
  @TempDir Path stateDir;

  /** Pipes the fixture through the topology and returns what hop 1 wrote, in input order. */
  static List<HopMessage> throughHop1(List<ParityFixture.Case> cases, Path stateDir)
      throws IOException {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-parity");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    try (TopologyTestDriver driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                ScorerTopologyTest.properties(),
                IngestService.fromClasspath(),
                ScorerTopologyTest.rules(),
                () -> 0L,
                new SimpleMeterRegistry(),
                new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1)),
                ScorerTopologyTest.ALL_READ),
            config)) {
      TestInputTopic<String, byte[]> inbound =
          driver.createInputTopic(
              "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
      TestOutputTopic<String, byte[]> hop2 =
          driver.createOutputTopic(
              "scorer.hop2.v1", new StringDeserializer(), new ByteArrayDeserializer());
      List<HopMessage> out = new ArrayList<>();
      for (ParityFixture.Case c : cases) {
        inbound.pipeInput(new TestRecord<>(c.key(), c.xmlBytes(), null, c.eventMs()));
        for (byte[] value : hop2.readValuesToList()) {
          HopMessage m = JSON.readValue(value, HopMessage.class);
          if (m.kind() == HopMessage.Kind.PAYMENT) {
            out.add(m);
          }
        }
      }
      return out;
    }
  }

  @Test
  void smallFixtureCreditorFeaturesMatchTheReference() throws IOException {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    List<HopMessage> hop1 = throughHop1(cases, stateDir);
    assertThat(hop1).hasSize(cases.size());
    List<double[]> actual = new ArrayList<>();
    for (int i = 0; i < cases.size(); i++) {
      assertThat(hop1.get(i).payment().uetr()).isEqualTo(cases.get(i).uetr());
      double[] row = new double[FeatureSpec.SIZE];
      List<Double> creditor = hop1.get(i).creditorFeatures();
      for (int f = 0; f < 5; f++) {
        row[18 + f] = creditor.get(f);
      }
      actual.add(row);
    }
    ParityFixture.Report report =
        ParityFixture.compare(SPEC, cases, actual, new int[] {18, 19, 20, 21, 22});
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }

  /**
   * Pipes cases through the whole topology, with the reorder buffers on as in the shipped scorer,
   * and returns each decision's 25 features, in order.
   */
  static List<double[]> throughTopology(List<ParityFixture.Case> cases, Path stateDir)
      throws IOException {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-parity");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    try (TopologyTestDriver driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                ScorerTopologyTest.properties(100),
                IngestService.fromClasspath(),
                ScorerTopologyTest.rules(),
                () -> 0L,
                new SimpleMeterRegistry(),
                new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1)),
                ScorerTopologyTest.ALL_READ),
            config)) {
      TestInputTopic<String, byte[]> inbound =
          driver.createInputTopic(
              "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
      TestOutputTopic<String, byte[]> decisions =
          driver.createOutputTopic(
              "payments.decisions.v1", new StringDeserializer(), new ByteArrayDeserializer());
      List<double[]> out = new ArrayList<>();
      for (ParityFixture.Case c : cases) {
        inbound.pipeInput(new TestRecord<>(c.key(), c.xmlBytes(), null, c.eventMs()));
        driver.advanceWallClockTime(Duration.ofMillis(100)); // it leaves hop 1
        driver.advanceWallClockTime(Duration.ofMillis(100)); // and hop 2
        for (byte[] value : decisions.readValuesToList()) {
          out.add(features(JSON.readTree(value)));
        }
      }
      System.out.println("state sizes: " + StateSizes.measure(driver));
      return out;
    }
  }

  static double[] features(JsonNode decision) {
    double[] row = new double[FeatureSpec.SIZE];
    for (int f = 0; f < FeatureSpec.SIZE; f++) {
      row[f] = decision.get("features").get(f).asDouble();
    }
    return row;
  }

  static final int[] ALL = java.util.stream.IntStream.range(0, FeatureSpec.SIZE).toArray();

  @Test
  void smallFixtureAll25FeaturesMatchTheReference() throws IOException {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    List<double[]> actual = throughTopology(cases, stateDir);
    assertThat(actual).hasSize(cases.size());
    ParityFixture.Report report = ParityFixture.compare(SPEC, cases, actual, ALL);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }

  /** The 50,000-payment dev-world slice (make parity); not in the default test run. */
  @Test
  @Tag("parity-50k")
  void slice50kMatchesTheReference() throws IOException {
    Path dir = Path.of(System.getProperty("parity.fixture", "build/fixtures/slice-50k"));
    List<ParityFixture.Case> cases = ParityFixture.load(dir);
    long started = System.nanoTime();
    List<double[]> actual = throughTopology(cases, stateDir);
    System.out.printf(
        "parity-50k: %d payments in %.1f s%n", cases.size(), (System.nanoTime() - started) / 1e9);
    ParityFixture.Report report = ParityFixture.compare(SPEC, cases, actual, ALL);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }

  /**
   * With a grace of an hour, a payment can only leave a hop because every sender has passed it. It
   * leaves within a few ticks, every feature still matches, and each task reports once per change.
   */
  @Test
  void paymentsDontWaitForTheGraceOnceEverySenderHasPassedThem() throws IOException {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL).subList(0, 400);
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-progress");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    List<double[]> actual = new ArrayList<>();
    try (TopologyTestDriver driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                ScorerTopologyTest.properties(3_600_000),
                IngestService.fromClasspath(),
                ScorerTopologyTest.rules(),
                () -> 0L,
                new SimpleMeterRegistry(),
                new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1)),
                ScorerTopologyTest.ALL_READ),
            config)) {
      TestInputTopic<String, byte[]> inbound =
          driver.createInputTopic(
              "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
      TestOutputTopic<String, byte[]> decisions =
          driver.createOutputTopic(
              "payments.decisions.v1", new StringDeserializer(), new ByteArrayDeserializer());
      TestOutputTopic<String, byte[]> hop1 =
          driver.createOutputTopic(
              "scorer.hop1.v1", new StringDeserializer(), new ByteArrayDeserializer());
      for (ParityFixture.Case c : cases) {
        inbound.pipeInput(new TestRecord<>(c.key(), c.xmlBytes(), null, c.eventMs()));
        for (int tick = 0; tick < 5; tick++) {
          driver.advanceWallClockTime(Duration.ofMillis(10));
        }
      }
      long last = cases.get(cases.size() - 1).eventMs();
      long passed = cases.stream().filter(c -> c.eventMs() < last).count();
      assertThat(decisions.getQueueSize()).isEqualTo(passed); // only the last still waits
      long reports = 0;
      for (TestRecord<String, byte[]> r : hop1.readRecordsToList()) {
        HopMessage m = JSON.readValue(r.value(), HopMessage.class);
        if (m.kind() == HopMessage.Kind.PROGRESS && m.eventMs() > Long.MIN_VALUE) {
          assertThat(r.key()).isEqualTo("0/1"); // task 0 of 1
          reports++;
        }
      }
      assertThat(reports)
          .isEqualTo(cases.stream().mapToLong(ParityFixture.Case::eventMs).distinct().count());
      driver.advanceWallClockTime(Duration.ofHours(1));
      driver.advanceWallClockTime(Duration.ofHours(1));
      for (byte[] value : decisions.readValuesToList()) {
        actual.add(features(JSON.readTree(value)));
      }
    }
    ParityFixture.Report report = ParityFixture.compare(SPEC, cases, actual, ALL);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }

  /**
   * Option 2's reorder buffers: the fixture arrives shuffled within blocks of 8 payments, the wall
   * clock passes the grace twice per block (once per hop), and every feature still matches.
   */
  @Test
  void theReorderBuffersRestoreEventTimeOrder() throws IOException {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-reorder");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    java.util.Map<String, double[]> byUetr = new java.util.HashMap<>();
    java.util.Random random = new java.util.Random(11);
    try (TopologyTestDriver driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                ScorerTopologyTest.properties(50),
                IngestService.fromClasspath(),
                ScorerTopologyTest.rules(),
                () -> 0L,
                new SimpleMeterRegistry(),
                new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1)),
                ScorerTopologyTest.ALL_READ),
            config)) {
      TestInputTopic<String, byte[]> inbound =
          driver.createInputTopic(
              "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
      TestOutputTopic<String, byte[]> decisions =
          driver.createOutputTopic(
              "payments.decisions.v1", new StringDeserializer(), new ByteArrayDeserializer());
      for (int start = 0; start < cases.size(); start += 8) {
        List<ParityFixture.Case> block =
            new ArrayList<>(cases.subList(start, Math.min(cases.size(), start + 8)));
        java.util.Collections.shuffle(block, random);
        for (ParityFixture.Case c : block) {
          inbound.pipeInput(new TestRecord<>(c.key(), c.xmlBytes(), null, c.eventMs()));
        }
        assertThat(decisions.isEmpty()).isTrue(); // held in the buffers until the grace passes
        driver.advanceWallClockTime(Duration.ofMillis(100));
        driver.advanceWallClockTime(Duration.ofMillis(100));
        for (byte[] value : decisions.readValuesToList()) {
          JsonNode d = JSON.readTree(value);
          byUetr.put(d.get("uetr").asString(), features(d));
        }
      }
    }
    List<double[]> actual = cases.stream().map(c -> byUetr.get(c.uetr())).toList();
    assertThat(actual).doesNotContainNull();
    ParityFixture.Report report = ParityFixture.compare(SPEC, cases, actual, ALL);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }
}
