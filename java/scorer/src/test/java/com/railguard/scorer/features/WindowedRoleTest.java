package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.WindowedRole.Role;
import com.railguard.scorer.features.WindowedRole.Summary;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.processor.api.MockProcessorContext;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;
import org.apache.kafka.streams.state.Stores;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** The sliding 1-hour and 24-hour summaries (M4 plan D2), exact for in-order events. */
class WindowedRoleTest {

  static final long H = 3_600_000L;
  static final long DAY = 86_400_000L;
  static final long T0 = 1_799_020_800_000L;

  private final AtomicInteger late = new AtomicInteger();
  private KeyValueStore<Bytes, byte[]> events;
  private WindowedRole roles;

  static KeyValueStore<Bytes, byte[]> store(String name) {
    KeyValueStore<Bytes, byte[]> s =
        Stores.keyValueStoreBuilder(
                Stores.inMemoryKeyValueStore(name), Serdes.Bytes(), Serdes.ByteArray())
            .withLoggingDisabled()
            .build();
    s.init(new MockProcessorContext<>().getStateStoreContext(), s);
    return s;
  }

  static int size(KeyValueStore<Bytes, byte[]> s) {
    int n = 0;
    try (KeyValueIterator<Bytes, byte[]> it = s.all()) {
      while (it.hasNext()) {
        it.next();
        n++;
      }
    }
    return n;
  }

  @BeforeEach
  void setUp() {
    events = store("events");
    roles =
        new WindowedRole(
            events, store("roles"), store("counterparties"), H, DAY, late::incrementAndGet);
  }

  private Summary at(long t) {
    return roles.advance("A", Role.OUT, t);
  }

  private void add(long t, String uetr, String cp, long cents, boolean newPayee) {
    roles.add("A", Role.OUT, t, uetr, cp, cents, newPayee);
  }

  @Test
  void theFirstDayOf1970CountsLikeAnyOther() {
    // A window that opens before 1970 has nothing to leave, and a negative time sorts last.
    at(600_000);
    add(600_000, "u1", "B", 100, true);
    at(1_200_000);
    add(1_200_000, "u2", "C", 100, true);
    Summary s = at(1_800_000);
    assertThat(s.count1h()).isEqualTo(2);
    assertThat(s.count24h()).isEqualTo(2);
  }

  @Test
  void anEmptyWindowIsNotScanned() {
    // At hop 1 a creditor's empty OUT window sits just before its IN events, and a RocksDB seek
    // there steps over every IN event the day window has deleted (ADR-010).
    List<String> calls = new ArrayList<>();
    roles =
        new WindowedRole(
            ReorderBufferTest.recording(events, calls),
            store("roles"),
            store("counterparties"),
            H,
            DAY,
            late::incrementAndGet);
    at(T0);
    add(T0, "u1", "B", 100, true);
    Summary s = at(T0 + 2 * DAY); // both windows still hold u1: it is scanned and evicted
    assertThat(s.count1h()).isZero();
    assertThat(s.count24h()).isZero();
    assertThat(size(events)).isZero();
    calls.clear();
    at(T0 + 3 * DAY);
    assertThat(calls).doesNotContain("range");
  }

  @Test
  void windowLowerEdgesAreInclusiveAndTheCurrentInstantCounts() {
    at(T0);
    add(T0, "u1", "B", 100, true);
    at(T0 + H - 1);
    add(T0 + H - 1, "u2", "C", 200, false);
    Summary s = at(T0 + H);
    assertThat(s.count1h()).isEqualTo(2); // T0 >= (T0 + H) - H: the lower edge counts
    assertThat(s.sum1hCents()).isEqualTo(300);
    s = at(T0 + H + 1);
    assertThat(s.count1h()).isEqualTo(1);
    assertThat(s.sum1hCents()).isEqualTo(200);
    assertThat(s.count24h()).isEqualTo(2);
    add(T0 + H + 1, "u3", "C", 50, false);
    s = at(T0 + H + 1); // same instant, later payment: the earlier one at this ms counts
    assertThat(s.count1h()).isEqualTo(2);
    assertThat(s.distinct24h()).isEqualTo(2);
    assertThat(s.newPayees24h()).isEqualTo(1);
  }

  @Test
  void leavingTheDayWindowUpdatesDistinctCountsAndDeletesEvents() {
    at(T0);
    add(T0, "u1", "B", 100, true);
    at(T0 + 1);
    add(T0 + 1, "u2", "B", 100, false);
    at(T0 + 2);
    add(T0 + 2, "u3", "C", 100, true);
    Summary s = at(T0 + DAY);
    assertThat(s.count24h()).isEqualTo(3);
    assertThat(s.distinct24h()).isEqualTo(2);
    s = at(T0 + DAY + 1); // u1 leaves; B is still there through u2
    assertThat(s.count24h()).isEqualTo(2);
    assertThat(s.distinct24h()).isEqualTo(2);
    assertThat(s.newPayees24h()).isEqualTo(1);
    s = at(T0 + DAY + 3); // u2 and u3 leave
    assertThat(s.count24h()).isZero();
    assertThat(s.distinct24h()).isZero();
    assertThat(s.sum24hCents()).isZero();
    assertThat(size(events)).isZero();
  }

  @Test
  void aLateEventLeavesTheSummaryWhereItIsAndIsCounted() {
    at(T0 + DAY);
    add(T0 + DAY, "u1", "B", 100, false);
    Summary before = at(T0 + DAY);
    Summary late1 = at(T0 + 5 * H);
    assertThat(late1).isEqualTo(before);
    assertThat(late.get()).isEqualTo(1);
    add(T0 + 5 * H, "u0", "C", 40, false); // inside the 24-hour window, outside the hour
    Summary s = at(T0 + DAY);
    assertThat(s.count24h()).isEqualTo(2);
    assertThat(s.count1h()).isEqualTo(1);
  }

  @Test
  void rolesAndAccountsAreIndependent() {
    at(T0);
    add(T0, "u1", "B", 100, false);
    assertThat(roles.advance("A", Role.IN, T0).count24h()).isZero();
    assertThat(roles.advance("AB", Role.OUT, T0).count24h()).isZero();
  }
}
