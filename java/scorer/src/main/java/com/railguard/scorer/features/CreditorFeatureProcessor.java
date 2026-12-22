package com.railguard.scorer.features;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.WindowedRole.Role;
import com.railguard.scorer.features.WindowedRole.Summary;
import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.topology.ScorerTopology;
import com.railguard.scorer.topology.StageTimers;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.processor.Cancellable;
import org.apache.kafka.streams.processor.PunctuationType;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueStore;

/**
 * Hop 1 (spec 9.3, M4 plan D1): keyed by the account receiving money. For a payment it reads the
 * creditor's state, computes features 18 to 22, records the inflow, then forwards the payment with
 * those features keyed by debtor and an INFLOW record keyed by creditor, in that order. OUTFLOW
 * records keep the account's own payments out, for cdt_out_count_1h and its first-seen time.
 */
public final class CreditorFeatureProcessor
    implements Processor<String, HopMessage, String, HopMessage> {

  private final Timer stageTimer;

  public static final String NAME = "hop1";
  static final String EVENTS = "hop1-events";
  static final String ROLES = "hop1-roles";
  static final String COUNTERPARTIES = "hop1-counterparties";
  static final String ACCOUNTS = "hop1-accounts";
  static final String REORDER = "hop1-reorder";
  public static final List<String> STORES =
      List.of(EVENTS, ROLES, COUNTERPARTIES, ACCOUNTS, REORDER);
  static final double DAY_MS = 86_400_000.0;

  private final FeatureSpec spec;
  private final ScorerProperties.Reorder reorder;
  private final LongSupplier readUntil;
  private final Progress.Partitioner toHop2;
  private ReorderBuffer buffer;
  private Cancellable tick;
  private final Counter late;
  private ProcessorContext<String, HopMessage> context;
  private WindowedRole roles;
  private KeyValueStore<Bytes, byte[]> accounts;

  CreditorFeatureProcessor(
      FeatureSpec spec,
      MeterRegistry meters,
      ScorerProperties.Reorder reorder,
      LongSupplier readUntil,
      Progress.Partitioner toHop2) {
    this.reorder = reorder;
    this.readUntil = readUntil;
    this.toHop2 = toHop2;
    this.stageTimer = StageTimers.timer(meters, "hop1");
    this.spec = spec;
    this.late = meters.counter("railguard_feature_late_events", "hop", "1");
  }

  /**
   * Adds the processor and its stores (persistent, with changelogs) under parent. toHop2 is the
   * partitioner of the sink it writes to.
   */
  public static void addTo(
      Topology topology,
      FeatureSpec spec,
      MeterRegistry meters,
      ScorerProperties.Reorder reorder,
      LongSupplier readUntil,
      Progress.Partitioner toHop2,
      String parent) {
    topology.addProcessor(
        NAME, () -> new CreditorFeatureProcessor(spec, meters, reorder, readUntil, toHop2), parent);
    for (String store : STORES) {
      topology.addStateStore(
          ScorerTopology.persistentStore(store, Serdes.Bytes(), Serdes.ByteArray()), NAME);
    }
  }

  @Override
  public void init(ProcessorContext<String, HopMessage> context) {
    this.context = context;
    this.roles =
        new WindowedRole(
            context.getStateStore(EVENTS),
            context.getStateStore(ROLES),
            context.getStateStore(COUNTERPARTIES),
            spec.windowMs("1h"),
            spec.windowMs("24h"),
            late::increment);
    this.accounts = context.getStateStore(ACCOUNTS);
    this.buffer = new ReorderBuffer(context.getStateStore(REORDER));
    if (reorder.graceMs() > 0) {
      Progress progress = new Progress(context, toHop2);
      tick =
          context.schedule(
              Duration.ofMillis(reorder.tickMs()),
              PunctuationType.WALL_CLOCK_TIME,
              now -> {
                buffer.drain(now, reorder.graceMs(), readUntil.getAsLong(), this::handle);
                progress.report(buffer.complete());
              });
    }
  }

  /** Kafka Streams may call init on this processor again, and never drops the old tick itself. */
  @Override
  public void close() {
    if (tick != null) {
      tick.cancel();
    }
  }

  @Override
  public void process(Record<String, HopMessage> record) {
    if (record.value().kind() == HopMessage.Kind.PROGRESS) {
      buffer.progress(record.key(), record.value().eventMs());
    } else if (reorder.graceMs() > 0) {
      buffer.add(record, context.currentSystemTimeMs());
    } else {
      handle(record);
    }
  }

  private void handle(Record<String, HopMessage> record) {
    long started = System.nanoTime();
    try {
      HopMessage m = record.value();
      long t = m.eventMs();
      switch (m.kind()) {
        case OUTFLOW -> {
          roles.advance(m.account(), Role.OUT, t);
          roles.add(m.account(), Role.OUT, t, m.uetr(), m.counterparty(), m.cents(), false);
          firstSeen(m.account(), t);
        }
        case PAYMENT -> {
          PaymentEvent e = m.payment();
          String creditor = e.creditorAccount();
          Summary in = roles.advance(creditor, Role.IN, t);
          Summary out = roles.advance(creditor, Role.OUT, t);
          double[] features = {
            in.count1h(),
            in.count24h(),
            in.distinct24h(),
            Math.min((t - firstSeen(creditor, t)) / DAY_MS, 365.0),
            out.count1h(),
          };
          roles.add(creditor, Role.IN, t, e.uetr(), e.debtorAccount(), e.amountCents(), false);
          context.forward(
              record.withKey(e.debtorAccount()).withValue(m.withCreditorFeatures(features)));
          context.forward(record.withKey(creditor).withValue(HopMessage.inflow(e)));
        }
        case INFLOW, PROGRESS ->
            throw new IllegalStateException("hop 1 has no feature work for " + m.kind());
      }
    } finally {
      stageTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
    }
  }

  /**
   * The account's first appearance in any payment so far, counting t: the minimum, so a record that
   * arrives after a later one still sets it (ADR-010).
   */
  private long firstSeen(String account, long t) {
    Bytes key = Bytes.wrap(account.getBytes(StandardCharsets.UTF_8));
    byte[] stored = accounts.get(key);
    long first = stored == null ? t : Math.min(ByteBuffer.wrap(stored).getLong(), t);
    if (stored == null || first != ByteBuffer.wrap(stored).getLong()) {
      accounts.put(key, ByteBuffer.allocate(8).putLong(first).array());
    }
    return first;
  }
}
