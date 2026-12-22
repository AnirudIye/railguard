package com.railguard.scorer.topology;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.dedupe.UetrDedupeProcessor;
import com.railguard.scorer.features.CreditorFeatureProcessor;
import com.railguard.scorer.features.DebtorFeatureProcessor;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.Progress;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.rules.RuleSet;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.Serde;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.state.KeyValueStore;
import org.apache.kafka.streams.state.StoreBuilder;
import org.apache.kafka.streams.state.Stores;

/**
 * The scorer topology (spec 9.3): inbound bytes, ingest (DLQ on error) and UETR dedupe, then hop 1
 * keyed by creditor and hop 2 keyed by debtor (M4 plan D1), then the decision.
 */
public final class ScorerTopology {

  public static final String DEDUPE_STORE = "uetr-seen";
  static final String DEDUPE = "dedupe";
  static final String DLQ = "dlq";

  /**
   * Changelog settings for every state store. The cleaner never compacts the segment being written,
   * and Kafka's default 1 GiB segment kept each changelog partition uncompacted for most of a
   * replay, which filled the disk (PROGRESS Open 22). 64 MiB segments let compaction keep each
   * changelog near its live state; tombstones go after 1 hour, not 24. No byte cap: retention.bytes
   * would delete live keys (90-day pair windows) that a restore needs.
   */
  static final Map<String, String> CHANGELOG_CONFIG =
      Map.of(
          "segment.bytes", String.valueOf(64 << 20),
          "delete.retention.ms", String.valueOf(Duration.ofHours(1).toMillis()));

  private ScorerTopology() {}

  /** A persistent key-value store whose changelog uses {@link #CHANGELOG_CONFIG}. */
  public static <K, V> StoreBuilder<KeyValueStore<K, V>> persistentStore(
      String name, Serde<K> keys, Serde<V> values) {
    return Stores.keyValueStoreBuilder(Stores.persistentKeyValueStore(name), keys, values)
        .withLoggingEnabled(CHANGELOG_CONFIG);
  }

  public static Topology build(
      ScorerProperties props,
      IngestService ingest,
      RuleSet rules,
      LongSupplier wallClock,
      MeterRegistry meters,
      ModelHolder holder,
      LongSupplier readUntil) {
    FeatureSpec spec = FeatureSpec.load();
    AtomicLong entriesKept = meters.gauge("railguard_dedupe_entries", new AtomicLong());
    Topology topology = new Topology();
    topology.addSource(
        "inbound", new StringDeserializer(), new ByteArrayDeserializer(), props.topics().inbound());
    topology.addProcessor(
        "ingest", () -> new IngestProcessor(ingest, wallClock, meters), "inbound");
    topology.addProcessor(
        DEDUPE,
        () -> new UetrDedupeProcessor(DEDUPE_STORE, props.dedupeRetention(), meters, entriesKept),
        "ingest");
    topology.addStateStore(persistentStore(DEDUPE_STORE, Serdes.String(), Serdes.Long()), DEDUPE);
    // Hop 1 is keyed by creditor, hop 2 by debtor (M4 plan D1); the hop topics carry HopMessages.
    Progress.Partitioner toHop1 = new Progress.Partitioner();
    Progress.Partitioner toHop2 = new Progress.Partitioner();
    topology.addProcessor("fan-out", () -> new HopFanOut(props.reorder(), toHop1), DEDUPE);
    topology.addSink(
        HopFanOut.TO_HOP1,
        props.topics().hop1(),
        new StringSerializer(),
        HopMessage.SERDE.serializer(),
        toHop1,
        "fan-out");
    topology.addSink(
        HopFanOut.TO_HOP2,
        props.topics().hop2(),
        new StringSerializer(),
        HopMessage.SERDE.serializer(),
        toHop2,
        "fan-out");
    topology.addSource(
        "from-hop1",
        new StringDeserializer(),
        HopMessage.SERDE.deserializer(),
        props.topics().hop1());
    CreditorFeatureProcessor.addTo(
        topology, spec, meters, props.reorder(), readUntil, toHop2, "from-hop1");
    topology.addSink(
        "hop1-to-hop2",
        props.topics().hop2(),
        new StringSerializer(),
        HopMessage.SERDE.serializer(),
        toHop2,
        CreditorFeatureProcessor.NAME);
    topology.addSource(
        "from-hop2",
        new StringDeserializer(),
        HopMessage.SERDE.deserializer(),
        props.topics().hop2());
    DebtorFeatureProcessor.addTo(topology, spec, meters, props.reorder(), readUntil, "from-hop2");
    topology.addProcessor(
        "decide",
        () -> new DecisionProcessor(rules, wallClock, holder, spec, meters),
        DebtorFeatureProcessor.NAME);
    topology.addSink(
        DLQ, props.topics().dlq(), new StringSerializer(), new ByteArraySerializer(), "ingest");
    topology.addSink(
        DecisionProcessor.SHADOW,
        props.topics().shadow(),
        new StringSerializer(),
        new ByteArraySerializer(),
        "decide");
    topology.addSink(
        DecisionProcessor.DECISIONS,
        props.topics().decisions(),
        new StringSerializer(),
        new ByteArraySerializer(),
        "decide");
    return topology;
  }
}
