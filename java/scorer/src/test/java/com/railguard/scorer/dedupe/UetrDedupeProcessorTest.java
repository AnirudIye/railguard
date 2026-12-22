package com.railguard.scorer.dedupe;

import static com.railguard.scorer.dedupe.UetrDedupeProcessor.BLOCK;
import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.ingest.PaymentEvent;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.time.Instant;
import java.util.concurrent.atomic.AtomicLong;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.processor.api.MockProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueStore;
import org.apache.kafka.streams.state.Stores;
import org.junit.jupiter.api.Test;

/** What the dedupe store remembers, and when it forgets (ADR-008). Times start at 0. */
class UetrDedupeProcessorTest {

  private static final long DAY = Duration.ofDays(1).toMillis();
  private static final long YEAR_2999 = Instant.parse("2999-01-01T00:00:00Z").toEpochMilli();

  private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
  private final AtomicLong kept = new AtomicLong();
  private int sent;

  /** One task's processor over its own empty store. */
  private UetrDedupeProcessor task(MockProcessorContext<String, PaymentEvent> context) {
    KeyValueStore<String, Long> store =
        Stores.keyValueStoreBuilder(
                Stores.inMemoryKeyValueStore("seen"), Serdes.String(), Serdes.Long())
            .withLoggingDisabled()
            .build();
    store.init(context.getStateStoreContext(), store);
    context.addStateStore(store);
    UetrDedupeProcessor p = new UetrDedupeProcessor("seen", Duration.ofDays(7), meters, kept);
    p.init(context);
    return p;
  }

  private static void pay(UetrDedupeProcessor p, String uetr, long t) {
    PaymentEvent payment =
        new PaymentEvent(
            uetr, null, null, null, null, null, 0, null, null, null, null, null, null, null, null);
    p.process(new Record<>(uetr, payment, t));
  }

  /** A block of new payments, all dated t: the processor looks at the time once a block. */
  private void block(UetrDedupeProcessor p, long t) {
    for (int i = 0; i < BLOCK; i++) {
      pay(p, "u" + sent++, t);
    }
  }

  private long scans() {
    return meters.get("railguard_dedupe_eviction").timer().count();
  }

  @Test
  void aPaymentIsForgottenAfterSevenDaysAndNotBefore() {
    MockProcessorContext<String, PaymentEvent> context = new MockProcessorContext<>();
    UetrDedupeProcessor p = task(context);
    pay(p, "first", 0);
    block(p, 7 * DAY);
    context.resetForwards();
    pay(p, "first", 7 * DAY);
    assertThat(context.forwarded()).isEmpty();
    block(p, 8 * DAY);
    context.resetForwards();
    pay(p, "first", 8 * DAY);
    assertThat(context.forwarded()).hasSize(1);
  }

  @Test
  void theStoreIsScannedOnceASimulatedDay() {
    UetrDedupeProcessor p = task(new MockProcessorContext<>());
    for (int hour = 0; hour < 48; hour++) {
      block(p, hour * DAY / 24);
    }
    assertThat(scans()).isEqualTo(2);
  }

  /** A sender with a broken clock: two payments in five are dated 2999, or 1970. */
  @Test
  void wildDatesNeitherEmptyTheStoreNorStopTheScans() {
    for (long wild : new long[] {YEAR_2999, 0}) {
      MockProcessorContext<String, PaymentEvent> context = new MockProcessorContext<>();
      UetrDedupeProcessor p = task(context);
      pay(p, "first", 20 * DAY);
      long before = scans();
      for (int day = 20; day <= 21; day++) {
        for (int i = 0; i < BLOCK; i++) {
          pay(p, "u" + sent++, i % 5 < 2 ? wild : day * DAY);
        }
      }
      assertThat(scans()).isEqualTo(before + 2);
      context.resetForwards();
      pay(p, "first", 21 * DAY);
      assertThat(context.forwarded()).isEmpty();
    }
  }

  /** A whole block dated 2999 does empty the store, but later scans must still run. */
  @Test
  void aBlockDatedFarAheadDoesNotStopTheScans() {
    UetrDedupeProcessor p = task(new MockProcessorContext<>());
    block(p, 20 * DAY);
    block(p, YEAR_2999);
    block(p, 21 * DAY);
    assertThat(scans()).isEqualTo(3);
  }

  @Test
  void theGaugeSumsTheTasksAndDropsAClosedTasksShare() {
    UetrDedupeProcessor a = task(new MockProcessorContext<>());
    UetrDedupeProcessor b = task(new MockProcessorContext<>());
    block(a, 0);
    block(b, 0);
    block(b, DAY);
    assertThat(kept.get()).isEqualTo(3 * BLOCK);
    a.close(); // a rebalance moves its partition away
    assertThat(kept.get()).isEqualTo(2 * BLOCK);
    b.close();
    assertThat(kept.get()).isZero();
  }
}
