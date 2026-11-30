package com.railguard.scorer.topology;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.dedupe.UetrDedupeProcessor;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.rules.RuleSet;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.function.LongSupplier;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.state.Stores;

/**
 * The M1 scorer topology (spec 9.3, walking skeleton): inbound bytes, then ingest (DLQ on error),
 * UETR dedupe and the rules, then decisions. One sub-topology, no repartition yet; M4 inserts the
 * two feature hops between dedupe and decide.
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
      MeterRegistry meters) {
    Topology topology = new Topology();
    topology.addSource(
        "inbound", new StringDeserializer(), new ByteArrayDeserializer(), props.topics().inbound());
    topology.addProcessor(
        "ingest", () -> new IngestProcessor(ingest, wallClock, meters), "inbound");
    topology.addProcessor(
        DEDUPE,
        () -> new UetrDedupeProcessor(DEDUPE_STORE, props.dedupeRetention(), meters),
        "ingest");
    topology.addStateStore(
        Stores.keyValueStoreBuilder(
            Stores.persistentKeyValueStore(DEDUPE_STORE), Serdes.String(), Serdes.Long()),
        DEDUPE);
    topology.addProcessor("decide", () -> new DecisionProcessor(rules, wallClock), DEDUPE);
    topology.addSink(
        DLQ, props.topics().dlq(), new StringSerializer(), new ByteArraySerializer(), "ingest");
    topology.addSink(
        "decisions",
        props.topics().decisions(),
        new StringSerializer(),
        new ByteArraySerializer(),
        "decide");
    return topology;
  }
}
