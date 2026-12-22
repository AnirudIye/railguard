package com.railguard.scorer.dedupe;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicLong;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.processor.api.MockProcessorContext;
import org.apache.kafka.streams.state.KeyValueStore;
import org.apache.kafka.streams.state.Stores;
import org.junit.jupiter.api.Test;

class UetrDedupeProcessorTest {

  /** One task's processor over its own store holding `entries` UETRs seen at time 0. */
  private static UetrDedupeProcessor task(
      SimpleMeterRegistry meters, AtomicLong kept, int entries, MockProcessorContext<?, ?> ctx) {
    KeyValueStore<String, Long> store =
        Stores.keyValueStoreBuilder(
                Stores.inMemoryKeyValueStore("seen"), Serdes.String(), Serdes.Long())
            .withLoggingDisabled()
            .build();
    store.init(ctx.getStateStoreContext(), store);
    ctx.addStateStore(store);
    for (int i = 0; i < entries; i++) {
      store.put("u" + i, 0L);
    }
    @SuppressWarnings({"unchecked", "rawtypes"})
    UetrDedupeProcessor p = new UetrDedupeProcessor("seen", Duration.ofDays(7), meters, kept);
    p.init((MockProcessorContext) ctx);
    ctx.scheduledPunctuators().get(0).getPunctuator().punctuate(1);
    return p;
  }

  @Test
  void theGaugeSumsTheTasksAndDropsAClosedTasksShare() {
    SimpleMeterRegistry meters = new SimpleMeterRegistry();
    AtomicLong kept = new AtomicLong();
    UetrDedupeProcessor a = task(meters, kept, 2, new MockProcessorContext<>());
    UetrDedupeProcessor b = task(meters, kept, 3, new MockProcessorContext<>());
    assertThat(kept.get()).isEqualTo(5);
    a.close(); // a rebalance moves its partition away
    assertThat(kept.get()).isEqualTo(3);
    b.close();
    assertThat(kept.get()).isZero();
  }

  /** Kafka Streams never drops the old schedule, so a revived task would scan its store twice. */
  @Test
  @SuppressWarnings({"unchecked", "rawtypes"})
  void aRevivedTaskScansOnceADay() {
    MockProcessorContext<?, ?> ctx = new MockProcessorContext<>();
    UetrDedupeProcessor p = task(new SimpleMeterRegistry(), new AtomicLong(), 1, ctx);
    p.close();
    p.init((MockProcessorContext) ctx);
    assertThat(ctx.scheduledPunctuators()).filteredOn(s -> !s.cancelled()).hasSize(1);
  }
}
