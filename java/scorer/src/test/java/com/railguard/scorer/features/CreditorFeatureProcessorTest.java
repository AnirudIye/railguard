package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.ingest.PaymentEvent;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.Random;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.state.KeyValueStore;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Hop 1 on its own, fed hop messages directly (M4 plan Review Focus 2). */
class CreditorFeatureProcessorTest {

  static final long T0 = 1_799_020_800_000L;
  static final long H = 3_600_000L;
  static final DateTimeFormatter MILLIS =
      DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);
  @TempDir Path stateDir;

  static PaymentEvent payment(int n, long t, String debtor, String creditor, long cents) {
    return new PaymentEvent(
        String.format("00000000-0000-4000-8000-%012d", n),
        "M",
        "E",
        "I",
        "T",
        MILLIS.format(Instant.ofEpochMilli(t)),
        cents,
        "CAD",
        debtor,
        debtor.substring(3, 6),
        "SIM A",
        creditor,
        creditor.substring(3, 6),
        "SIM B",
        null);
  }

  @Test
  void theBusiestCreditorStaysExactAndEveryStoredValueStaysSmall() {
    Random rng = new Random(7);
    String creditor = "CA-911-000000099999";
    List<PaymentEvent> payments = new ArrayList<>();
    long t = T0;
    for (int n = 0; n < 40_000; n++) {
      t += rng.nextInt(5) == 0 ? 0 : rng.nextInt(9_000); // about 2 days, some equal timestamps
      String debtor = String.format("CA-905-%012d", rng.nextInt(500));
      payments.add(payment(n, t, debtor, creditor, 1 + rng.nextInt(100_000)));
    }
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "hop1-busy");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    Topology topology = new Topology();
    topology.addSource(
        "in", Serdes.String().deserializer(), HopMessage.SERDE.deserializer(), "hop1");
    CreditorFeatureProcessor.addTo(
        topology,
        FeatureSpec.load(),
        new SimpleMeterRegistry(),
        new ScorerProperties.Reorder(0, 10),
        () -> Long.MAX_VALUE,
        new Progress.Partitioner(),
        "in");
    topology.addSink(
        "out",
        "hop2",
        Serdes.String().serializer(),
        HopMessage.SERDE.serializer(),
        CreditorFeatureProcessor.NAME);
    Map<String, Long> lastSeen = new HashMap<>();
    try (TopologyTestDriver driver = new TopologyTestDriver(topology, config)) {
      TestInputTopic<String, HopMessage> in =
          driver.createInputTopic(
              "hop1", Serdes.String().serializer(), HopMessage.SERDE.serializer());
      TestOutputTopic<String, HopMessage> out =
          driver.createOutputTopic(
              "hop2", Serdes.String().deserializer(), HopMessage.SERDE.deserializer());
      List<Long> times = new ArrayList<>();
      for (PaymentEvent p : payments) {
        long ms = Instant.parse(p.createdAt()).toEpochMilli();
        in.pipeInput(creditor, HopMessage.payment(p), ms);
        HopMessage forwarded = out.readValuesToList().get(0);
        // an oracle independent of the windowed state: binary search on times, last-seen per sender
        int lo1 = lowerBound(times, ms - H);
        int lo24 = lowerBound(times, ms - 24 * H);
        long distinct = lastSeen.values().stream().filter(s -> s >= ms - 24 * H).count();
        List<Double> f = forwarded.creditorFeatures();
        assertThat(f.get(0)).isEqualTo((double) (times.size() - lo1));
        assertThat(f.get(1)).isEqualTo((double) (times.size() - lo24));
        assertThat(f.get(2)).isEqualTo((double) distinct);
        times.add(ms);
        lastSeen.put(p.debtorAccount(), ms);
      }
      int biggest = 0;
      for (String name : CreditorFeatureProcessor.STORES) {
        KeyValueStore<?, byte[]> store = driver.getKeyValueStore(name);
        try (var it = store.all()) {
          while (it.hasNext()) {
            biggest = Math.max(biggest, it.next().value.length);
          }
        }
      }
      assertThat(biggest).isLessThan(64 * 1024);
    }
  }

  private static int lowerBound(List<Long> sorted, long value) {
    int lo = 0;
    int hi = sorted.size();
    while (lo < hi) {
      int mid = (lo + hi) >>> 1;
      if (sorted.get(mid) < value) {
        lo = mid + 1;
      } else {
        hi = mid;
      }
    }
    return lo;
  }

  /** Hop 1 alone with no reorder buffer, so tests can feed it out of order. */
  private static TopologyTestDriver hop1(Path stateDir) {
    return hop1(stateDir, new ScorerProperties.Reorder(0, 10), () -> Long.MAX_VALUE);
  }

  private static TopologyTestDriver hop1(
      Path stateDir, ScorerProperties.Reorder reorder, LongSupplier readUntil) {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "hop1-alone");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    Topology topology = new Topology();
    topology.addSource(
        "in", Serdes.String().deserializer(), HopMessage.SERDE.deserializer(), "hop1");
    CreditorFeatureProcessor.addTo(
        topology,
        FeatureSpec.load(),
        new SimpleMeterRegistry(),
        reorder,
        readUntil,
        new Progress.Partitioner(),
        "in");
    topology.addSink(
        "out",
        "hop2",
        Serdes.String().serializer(),
        HopMessage.SERDE.serializer(),
        CreditorFeatureProcessor.NAME);
    return new TopologyTestDriver(topology, config);
  }

  /** The grace says nothing about a fan-out task that may only be late (ADR-018). */
  @Test
  void theGraceDoesNotCountWhileSomethingOlderIsUnread() {
    String c = "CA-911-000000000777";
    AtomicLong readUntil = new AtomicLong(Long.MIN_VALUE);
    try (TopologyTestDriver driver =
        hop1(stateDir, new ScorerProperties.Reorder(100, 10), readUntil::get)) {
      TestOutputTopic<String, HopMessage> out =
          driver.createOutputTopic(
              "hop2", Serdes.String().deserializer(), HopMessage.SERDE.deserializer());
      driver
          .createInputTopic("hop1", Serdes.String().serializer(), HopMessage.SERDE.serializer())
          .pipeInput(c, HopMessage.payment(payment(1, T0, "CA-905-000000000001", c, 100)), T0);
      driver.advanceWallClockTime(Duration.ofSeconds(1));
      assertThat(out.readValuesToList()).noneMatch(m -> m.kind() == HopMessage.Kind.PAYMENT);
      readUntil.set(Long.MAX_VALUE);
      driver.advanceWallClockTime(Duration.ofMillis(10));
      assertThat(out.readValuesToList()).hasSize(1);
    }
  }

  @Test
  void anEarlierFirstAppearanceThatArrivesLateStillSetsTheAge() {
    String c = "CA-911-000000000777";
    try (TopologyTestDriver driver = hop1(stateDir)) {
      TestInputTopic<String, HopMessage> in =
          driver.createInputTopic(
              "hop1", Serdes.String().serializer(), HopMessage.SERDE.serializer());
      TestOutputTopic<String, HopMessage> out =
          driver.createOutputTopic(
              "hop2", Serdes.String().deserializer(), HopMessage.SERDE.deserializer());
      in.pipeInput(
          c,
          HopMessage.payment(payment(1, T0 + 10 * H, "CA-905-000000000001", c, 100)),
          T0 + 10 * H);
      // c paid someone at T0 + 5h; that OUTFLOW reaches hop 1 after the payment above
      in.pipeInput(
          c, HopMessage.outflow(payment(2, T0 + 5 * H, c, "CA-905-000000000002", 100)), T0 + 5 * H);
      in.pipeInput(
          c,
          HopMessage.payment(payment(3, T0 + 20 * H, "CA-905-000000000003", c, 100)),
          T0 + 20 * H);
      List<HopMessage> payments =
          out.readValuesToList().stream().filter(m -> m.kind() == HopMessage.Kind.PAYMENT).toList();
      assertThat(payments.get(1).creditorFeatures().get(3))
          .isEqualTo((20 - 5) / 24.0); // first seen 5h
    }
  }
}
