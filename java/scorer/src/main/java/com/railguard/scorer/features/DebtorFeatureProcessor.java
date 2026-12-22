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
 * Hop 2 (spec 9.3, M4 plan D1): keyed by the account paying. INFLOW records keep the account's
 * payments in. For a payment it reads the debtor and pair state, computes features 6 to 17, 23 and
 * 24, joins them with features 0 to 5 and hop 1's 18 to 22, records the payment, and forwards it to
 * be scored. Each formula copies rg_features.reference.
 *
 * <p>Pairs are never deleted: pair_secs_since_last needs to know a pair ever paid, however long ago
 * (the reference keeps every pair's last time and caps the feature at 90 days). Each pair's 90-day
 * time list is pruned when the pair is touched, so state grows with distinct pairs only.
 */
public final class DebtorFeatureProcessor
    implements Processor<String, HopMessage, String, FeaturedPayment> {

  private final Timer stageTimer;

  public static final String NAME = "hop2";
  static final String EVENTS = "hop2-events";
  static final String ROLES = "hop2-roles";
  static final String COUNTERPARTIES = "hop2-counterparties";
  static final String ACCOUNTS = "hop2-accounts";
  static final String REORDER = "hop2-reorder";
  static final String PAIRS = "hop2-pairs";
  public static final List<String> STORES =
      List.of(EVENTS, ROLES, COUNTERPARTIES, ACCOUNTS, PAIRS, REORDER);
  static final double DAY_MS = 86_400_000.0;
  static final double SECS_30D = 2_592_000.0;
  static final double SECS_90D = 7_776_000.0;

  private final FeatureSpec spec;
  private final ScorerProperties.Reorder reorder;
  private final LongSupplier readUntil;
  private ReorderBuffer buffer;
  private Cancellable tick;
  private final Counter late;
  private ProcessorContext<String, FeaturedPayment> context;
  private WindowedRole roles;
  private KeyValueStore<Bytes, byte[]> accounts;
  private KeyValueStore<Bytes, byte[]> pairs;
  private long pairWindowMs;

  DebtorFeatureProcessor(
      FeatureSpec spec,
      MeterRegistry meters,
      ScorerProperties.Reorder reorder,
      LongSupplier readUntil) {
    this.reorder = reorder;
    this.readUntil = readUntil;
    this.stageTimer = StageTimers.timer(meters, "hop2");
    this.spec = spec;
    this.late = meters.counter("railguard_feature_late_events", "hop", "2");
  }

  /** Adds the processor and its stores (persistent, with changelogs) under parent. */
  public static void addTo(
      Topology topology,
      FeatureSpec spec,
      MeterRegistry meters,
      ScorerProperties.Reorder reorder,
      LongSupplier readUntil,
      String parent) {
    topology.addProcessor(
        NAME, () -> new DebtorFeatureProcessor(spec, meters, reorder, readUntil), parent);
    for (String store : STORES) {
      topology.addStateStore(
          ScorerTopology.persistentStore(store, Serdes.Bytes(), Serdes.ByteArray()), NAME);
    }
  }

  @Override
  public void init(ProcessorContext<String, FeaturedPayment> context) {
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
    this.pairs = context.getStateStore(PAIRS);
    this.pairWindowMs = spec.windowMs("90d");
    this.buffer = new ReorderBuffer(context.getStateStore(REORDER));
    if (reorder.graceMs() > 0) {
      tick =
          context.schedule(
              Duration.ofMillis(reorder.tickMs()),
              PunctuationType.WALL_CLOCK_TIME,
              now -> buffer.drain(now, reorder.graceMs(), readUntil, this::handle));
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
        case INFLOW -> {
          roles.advance(m.account(), Role.IN, t);
          roles.add(m.account(), Role.IN, t, m.uetr(), m.counterparty(), m.cents(), false);
          putAccount(m.account(), account(m.account(), t).received(t));
        }
        case PAYMENT -> {
          PaymentEvent e = m.payment();
          context.forward(record.withValue(new FeaturedPayment(e, features(e, m, t))));
        }
        case EXPECTED -> {} // only a buffer needs to know
        case OUTFLOW, PROGRESS ->
            throw new IllegalStateException("hop 2 has no feature work for " + m.kind());
      }
    } finally {
      stageTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
    }
  }

  private FeatureVector features(PaymentEvent e, HopMessage m, long t) {
    String debtor = e.debtorAccount();
    long cents = e.amountCents();
    Summary out = roles.advance(debtor, Role.OUT, t);
    Summary in = roles.advance(debtor, Role.IN, t);
    AccountState account = account(debtor, t);
    Bytes pairKey = pairKey(debtor, e.creditorAccount());
    byte[] storedPair = pairs.get(pairKey);
    PairState pair = storedPair == null ? null : PairState.fromBytes(storedPair);
    int pairCount = pair == null ? 0 : pair.since(t - pairWindowMs).times().size();
    double median = account.median();

    double[] v = new double[FeatureSpec.SIZE];
    System.arraycopy(PaymentFeatures.compute(e, spec), 0, v, 0, 6);
    v[6] = out.count1h();
    v[7] = out.count24h();
    v[8] = Math.log1p(out.sum24hCents() / 100.0);
    v[9] = Double.isNaN(median) ? -1.0 : cents / median;
    v[10] = pairCount == 0 ? 1 : 0;
    v[11] = out.newPayees24h();
    v[12] = out.distinct24h();
    v[13] = since(t, account.lastOut(), SECS_30D);
    v[14] = Math.min((t - account.firstSeen()) / DAY_MS, 365.0);
    v[15] = Math.log1p(in.sum1hCents() / 100.0);
    v[16] = since(t, account.lastIn(), SECS_30D);
    v[17] = Math.min(in.sum24hCents() / (double) (out.sum24hCents() + cents), 10.0);
    for (int f = 0; f < 5; f++) {
      v[18 + f] = m.creditorFeatures().get(f);
    }
    v[23] = pairCount;
    v[24] = pair == null ? -1.0 : since(t, pair.last(), SECS_90D);

    roles.add(debtor, Role.OUT, t, e.uetr(), e.creditorAccount(), cents, pairCount == 0);
    putAccount(debtor, account.sent(t, cents));
    PairState next =
        (pair == null ? new PairState(t, List.of()) : pair.since(t - pairWindowMs)).paid(t);
    pairs.put(pairKey, next.toBytes());
    return new FeatureVector(spec, v);
  }

  /** Seconds since last, or -1 for never. A late payment can precede last: it gets 0. */
  private static double since(long t, long last, double capSeconds) {
    return last == AccountState.NONE ? -1.0 : Math.clamp((t - last) / 1000.0, 0.0, capSeconds);
  }

  private AccountState account(String id, long t) {
    byte[] stored = accounts.get(Bytes.wrap(id.getBytes(StandardCharsets.UTF_8)));
    return stored == null ? AccountState.first(t) : AccountState.fromBytes(stored).touch(t);
  }

  private void putAccount(String id, AccountState state) {
    accounts.put(Bytes.wrap(id.getBytes(StandardCharsets.UTF_8)), state.toBytes());
  }

  private static Bytes pairKey(String debtor, String creditor) {
    return Bytes.wrap((debtor + "\u0000" + creditor).getBytes(StandardCharsets.UTF_8));
  }
}
