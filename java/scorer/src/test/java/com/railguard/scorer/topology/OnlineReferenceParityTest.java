package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.ParityFixture;
import com.railguard.scorer.ingest.IngestService;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.nio.file.Path;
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
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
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
                new SimpleMeterRegistry()),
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
}
