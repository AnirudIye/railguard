package com.railguard.scorer.topology;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.dedupe.UetrDedupeProcessor;
import com.railguard.scorer.features.CreditorFeatureProcessor;
import com.railguard.scorer.features.DebtorFeatureProcessor;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.rules.RuleSet;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.state.Stores;

/**
 * The scorer topology (spec 9.3): inbound bytes, ingest (DLQ on error) and UETR dedupe, then hop 1
 * keyed by creditor and hop 2 keyed by debtor (M4 plan D1), then the decision.
 */
public final class ScorerTopology {

  public static final String DEDUPE_STORE = "uetr-seen";
  static final String DEDUPE = "dedupe";
  static final String DLQ = "dlq";

  private ScorerTopology() {}

  public static Topology build(
      ScorerProperties props,
      IngestService ingest,
      RuleSet rules,
      LongSupplier wallClock,
      MeterRegistry meters,
      ModelHolder holder) {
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
    topology.addStateStore(
        Stores.keyValueStoreBuilder(
            Stores.persistentKeyValueStore(DEDUPE_STORE), Serdes.String(), Serdes.Long()),
        DEDUPE);
    // Hop 1 is keyed by creditor, hop 2 by debtor (M4 plan D1); the hop topics carry HopMessages.
    topology.addProcessor("fan-out", HopFanOut::new, DEDUPE);
    topology.addSink(
        "to-hop1",
        props.topics().hop1(),
        new StringSerializer(),
        HopMessage.SERDE.serializer(),
        "fan-out");
    topology.addSource(
        "from-hop1",
        new StringDeserializer(),
        HopMessage.SERDE.deserializer(),
        props.topics().hop1());
    CreditorFeatureProcessor.addTo(topology, spec, meters, props.reorder(), "from-hop1");
    topology.addSink(
        "to-hop2",
        props.topics().hop2(),
        new StringSerializer(),
        HopMessage.SERDE.serializer(),
        CreditorFeatureProcessor.NAME);
    topology.addSource(
        "from-hop2",
        new StringDeserializer(),
        HopMessage.SERDE.deserializer(),
        props.topics().hop2());
    DebtorFeatureProcessor.addTo(topology, spec, meters, props.reorder(), "from-hop2");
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
