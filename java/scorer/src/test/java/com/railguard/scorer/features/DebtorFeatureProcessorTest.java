package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.config.ScorerProperties;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.Record;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Hop 2's per-account state stays right when its records arrive out of order (ADR-010). */
class DebtorFeatureProcessorTest {

  static final long T0 = CreditorFeatureProcessorTest.T0;
  static final long H = CreditorFeatureProcessorTest.H;
  static final FeatureSpec SPEC = FeatureSpec.load();
  @TempDir Path stateDir;

  @Test
  void aLatePaymentDoesNotMoveTheLastPaymentTimesBackwards() {
    String d = "CA-905-000000000001";
    List<FeatureVector> seen = new ArrayList<>();
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "hop2-order");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    Topology topology = new Topology();
    topology.addSource(
        "in", Serdes.String().deserializer(), HopMessage.SERDE.deserializer(), "hop2");
    DebtorFeatureProcessor.addTo(
        topology,
        SPEC,
        new SimpleMeterRegistry(),
        new ScorerProperties.Reorder(0, 10),
        () -> Long.MAX_VALUE,
        "in");
    topology.addProcessor(
        "collect",
        () ->
            (Processor<String, FeaturedPayment, Void, Void>)
                (Record<String, FeaturedPayment> r) -> seen.add(r.value().features()),
        DebtorFeatureProcessor.NAME);
    try (TopologyTestDriver driver = new TopologyTestDriver(topology, config)) {
      TestInputTopic<String, HopMessage> in =
          driver.createInputTopic(
              "hop2", Serdes.String().serializer(), HopMessage.SERDE.serializer());
      for (long[] p : new long[][] {{1, 10}, {2, 5}, {3, 11}}) { // payment 2 (at 5h) arrives late
        HopMessage m =
            HopMessage.payment(
                    CreditorFeatureProcessorTest.payment(
                        (int) p[0], T0 + p[1] * H, d, "CA-911-00000000000" + p[0], 100))
                .withCreditorFeatures(new double[5]);
        in.pipeInput(d, m, T0 + p[1] * H);
      }
      in.pipeInput(
          "CA-911-000000000009",
          HopMessage.inflow(
              CreditorFeatureProcessorTest.payment(9, T0 + 9 * H, "CA-905-000000000099", d, 100)),
          T0 + 9 * H);
      in.pipeInput(
          "CA-911-000000000009",
          HopMessage.inflow(
              CreditorFeatureProcessorTest.payment(8, T0 + 8 * H, "CA-905-000000000098", d, 100)),
          T0 + 8 * H);
      HopMessage last =
          HopMessage.payment(
                  CreditorFeatureProcessorTest.payment(
                      4, T0 + 12 * H, d, "CA-911-000000000004", 100))
              .withCreditorFeatures(new double[5]);
      in.pipeInput(d, last, T0 + 12 * H);
    }
    assertThat(seen.get(1).get("dbt_secs_since_last_out"))
        .isZero(); // the 5h payment, after the 10h one: a time can't be less than none
    FeatureVector f = seen.get(seen.size() - 1);
    assertThat(f.get("dbt_secs_since_last_out"))
        .isEqualTo(3600.0); // the 11h payment, not the late 5h one
    assertThat(f.get("dbt_secs_since_last_in"))
        .isEqualTo(3 * 3600.0); // the 9h inflow, not the late 8h one
    assertThat(f.get("dbt_age_days"))
        .isEqualTo((12 - 5) / 24.0); // first seen 5h, though it arrived second
  }
}
