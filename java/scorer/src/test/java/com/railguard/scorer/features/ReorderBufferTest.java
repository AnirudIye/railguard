package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueStore;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** The event-time reorder buffer in front of each hop (Anirud's option 2, M4 Task 9). */
class ReorderBufferTest {

  private ReorderBuffer buffer;
  private final List<Record<String, HopMessage>> released = new ArrayList<>();

  static HopMessage message(HopMessage.Kind kind, long t, String uetr) {
    return new HopMessage(
        kind, null, null, "CA-905-000000000001", "CA-911-000000000002", t, uetr, 100);
  }

  static Record<String, HopMessage> record(HopMessage.Kind kind, long t, String uetr) {
    RecordHeaders headers = new RecordHeaders();
    headers.add("rg-run-id", ("run-" + uetr).getBytes(StandardCharsets.UTF_8));
    return new Record<>("key-" + uetr, message(kind, t, uetr), t, headers);
  }

  @BeforeEach
  void setUp() {
    buffer = new ReorderBuffer(WindowedRoleTest.store("reorder"));
  }

  private List<String> drain(long now, long grace) {
    return drain(now, grace, Long.MAX_VALUE); // nothing is left to read
  }

  private List<String> drain(long now, long grace, long readUntil) {
    released.clear();
    buffer.drain(now, grace, () -> readUntil, released::add);
    return released.stream().map(r -> r.value().uetr() + ":" + r.value().kind()).toList();
  }

  @Test
  void releasesInEventTimeThenUetrOrderOnceTheGraceHasPassed() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 300, "c"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "b"), 1_001);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_002);
    assertThat(drain(1_040, 50)).isEmpty(); // nothing has waited 50 ms
    assertThat(drain(1_060, 50)).containsExactly("a:PAYMENT", "b:PAYMENT", "c:PAYMENT");
    assertThat(drain(5_000, 50)).isEmpty();
  }

  @Test
  void asksWhatIsUnreadOnlyWhileSomethingWaits() {
    AtomicInteger asked = new AtomicInteger();
    Runnable drain = () -> buffer.drain(1_000, 50, () -> asked.incrementAndGet(), released::add);
    drain.run(); // the first drain can't know yet
    asked.set(0);
    drain.run();
    assertThat(asked).hasValue(0);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    drain.run();
    assertThat(asked).hasPositiveValue();
  }

  @Test
  void aYoungRecordAtTheHeadHoldsBackLaterOnes() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_040); // arrives late, sorts first
    assertThat(drain(1_060, 50)).isEmpty();
    assertThat(drain(1_090, 50)).containsExactly("a:PAYMENT", "b:PAYMENT");
  }

  @Test
  void whatEverySenderHasPassedLeavesWithoutWaiting() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 300, "c"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    buffer.progress("0/2", 250);
    assertThat(drain(1_001, 50)).isEmpty(); // sender 1 hasn't reported: it may hold an earlier one
    buffer.progress("1/2", 200);
    assertThat(drain(1_002, 50)).containsExactly("a:PAYMENT"); // sender 1 may send more at 200
    buffer.progress("1/2", 900);
    assertThat(drain(1_003, 50)).containsExactly("b:PAYMENT");
    assertThat(buffer.complete()).isEqualTo(250);
    assertThat(drain(1_060, 50)).containsExactly("c:PAYMENT"); // sender 0 went quiet: the grace
  }

  @Test
  void theGraceOnlyCountsOnceEverythingFromBeforeTheRecordHasBeenRead() { // else a task is behind
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_010);
    assertThat(drain(9_000, 50, 999)).isEmpty();
    assertThat(drain(9_000, 50, 1_000)).containsExactly("a:PAYMENT");
    buffer.progress("0/1", 201); // a report still releases at once
    assertThat(drain(9_001, 50, 1_000)).containsExactly("b:PAYMENT");
  }

  @Test
  void noRecordWaitsLongerThanTheLimitOrALongerGrace() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    long limit = 1_000 + ReorderBuffer.LIMIT_MS;
    assertThat(drain(1_000, 50, 0)).isEmpty();
    assertThat(drain(limit - 1, 50, 0)).isEmpty();
    assertThat(drain(limit, 600_000, 0)).isEmpty();
    assertThat(drain(limit, 50, 0)).containsExactly("a:PAYMENT");
  }

  @Test
  void aPaymentThatHop1StillHasIsWaitedFor() { // no report and no grace says that it has come
    buffer.add(record(HopMessage.Kind.EXPECTED, 100, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.INFLOW, 200, "b"), 1_000);
    buffer.progress("0/1", 900);
    assertThat(drain(9_000, 50)).isEmpty();
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 9_001);
    assertThat(drain(9_001, 50)).containsExactly("a:PAYMENT", "b:INFLOW");
  }

  @Test
  void itIsStillWaitedForAfterARestart() {
    KeyValueStore<Bytes, byte[]> store = WindowedRoleTest.store("reorder");
    ReorderBuffer before = new ReorderBuffer(store);
    before.add(record(HopMessage.Kind.EXPECTED, 100, "a"), 1_000);
    before.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    buffer = new ReorderBuffer(store);
    assertThat(drain(9_000, 50)).isEmpty();
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 9_001);
    assertThat(drain(9_001, 50)).containsExactly("a:PAYMENT", "b:PAYMENT");
  }

  @Test
  void anExpectedPaymentServesItsGraceWhileHop1HasIt() {
    buffer.add(record(HopMessage.Kind.EXPECTED, 100, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_100);
    assertThat(drain(1_101, 50, 1_000)).containsExactly("a:PAYMENT");
  }

  /** When a payment dated far ahead leaves, if it comes at comesAt and others come all the time. */
  private long leavesAmongOthers(long comesAt) {
    for (long now = 1_000; now < 2 * ReorderBuffer.GIVE_UP_MS; now += 50) {
      if (now == comesAt) {
        buffer.add(record(HopMessage.Kind.PAYMENT, Long.MAX_VALUE, "ahead"), now);
      }
      buffer.add(record(HopMessage.Kind.PAYMENT, now, "other"), now);
      if (drain(now, 50).contains("ahead:PAYMENT")) {
        return now;
      }
    }
    return Long.MAX_VALUE;
  }

  @Test
  void aPaymentDatedFarAheadDoesNotWaitForTheOthersToStop() {
    long limit = 1_000 + ReorderBuffer.GIVE_UP_MS;
    assertThat(leavesAmongOthers(1_000)).isBetween(limit, limit + ReorderBuffer.LOOK_PAST_MS);
  }

  @Test
  void itDoesNotWaitAllOverAgainAtHop2() {
    buffer.add(record(HopMessage.Kind.EXPECTED, Long.MAX_VALUE, "ahead"), 1_000);
    long fromHop1 = 1_000 + ReorderBuffer.GIVE_UP_MS + ReorderBuffer.LOOK_PAST_MS;
    assertThat(leavesAmongOthers(fromHop1))
        .isBetween(fromHop1, fromHop1 + ReorderBuffer.LOOK_PAST_MS);
  }

  @Test
  void aQueueLongerThanThatStillLeavesInOrder() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    long now = 1_000 + ReorderBuffer.GIVE_UP_MS;
    long readUntil = 999; // what may come before b is still unread
    assertThat(drain(1_000, 50, readUntil)).isEmpty();
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), now);
    assertThat(drain(now, 50, readUntil)).isEmpty();
    assertThat(drain(now + ReorderBuffer.LIMIT_MS, 50, readUntil))
        .containsExactly("a:PAYMENT", "b:PAYMENT");
  }

  @Test
  void aPaymentThatNeverComesIsGivenUp() {
    KeyValueStore<Bytes, byte[]> store = WindowedRoleTest.store("reorder");
    buffer = new ReorderBuffer(store);
    drain(-2 * ReorderBuffer.GIVE_UP_MS, 50); // the task has been running for a while
    buffer.add(record(HopMessage.Kind.EXPECTED, 100, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    long limit = 1_000 + ReorderBuffer.GIVE_UP_MS;
    assertThat(drain(1_000, 50)).isEmpty();
    assertThat(drain(limit - 1, 50)).isEmpty();
    assertThat(drain(limit, 50)).containsExactly("b:PAYMENT");
    assertThat(WindowedRoleTest.size(store)).isZero();
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), limit); // it comes after all
    assertThat(drain(limit + 50, 50)).containsExactly("a:PAYMENT");
  }

  /** A drain runs inside one transaction, and the broker cancels a transaction after 10 s. */
  @Test
  void aLongQueueLeavesInPieces() {
    for (int i = 0; i < 2_500; i++) {
      buffer.add(record(HopMessage.Kind.PAYMENT, i, "%04d".formatted(i)), 1_000);
    }
    List<String> left = new ArrayList<>();
    List<Integer> sizes = new ArrayList<>();
    for (int i = 0; i < 4; i++) {
      List<String> piece = drain(9_000 + i, 50);
      sizes.add(piece.size());
      left.addAll(piece);
    }
    assertThat(sizes).containsExactly(1_000, 1_000, 500, 0);
    assertThat(left).isSorted().hasSize(2_500);
  }

  @Test
  void lookingPastTheFirstLeavesInPiecesToo() {
    for (int i = 0; i < 1_500; i++) {
      buffer.add(record(HopMessage.Kind.PAYMENT, 200, "%04d".formatted(i)), 1_000);
    }
    assertThat(drain(1_000, 50)).isEmpty();
    long now = 1_000 + ReorderBuffer.GIVE_UP_MS;
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "first"), now);
    assertThat(drain(now, 50)).hasSize(1_000);
  }

  @Test
  void aSenderThatStartsAgainFromAnEarlierTimeIsWaitedFor() { // a second replay
    buffer.progress("0/1", 5_000);
    buffer.progress("0/1", 100);
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "a"), 1_000);
    assertThat(drain(1_001, 50)).isEmpty();
  }

  @Test
  void aPaymentComesBeforeItsOwnActivityRecord() {
    buffer.add(record(HopMessage.Kind.OUTFLOW, 100, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    assertThat(drain(2_000, 50)).containsExactly("a:PAYMENT", "a:OUTFLOW");
  }

  @Test
  void keyTimestampAndHeadersSurviveTheBuffer() {
    buffer.add(record(HopMessage.Kind.INFLOW, 123, "z"), 1_000);
    drain(2_000, 50);
    Record<String, HopMessage> r = released.get(0);
    assertThat(r.key()).isEqualTo("key-z");
    assertThat(r.timestamp()).isEqualTo(123);
    assertThat(new String(r.headers().lastHeader("rg-run-id").value(), StandardCharsets.UTF_8))
        .isEqualTo("run-z");
    assertThat(r.value()).isEqualTo(message(HopMessage.Kind.INFLOW, 123, "z"));
  }

  /** The store, recording the name of every method the buffer calls on it. */
  @SuppressWarnings("unchecked")
  static KeyValueStore<Bytes, byte[]> recording(
      KeyValueStore<Bytes, byte[]> store, List<String> calls) {
    return (KeyValueStore<Bytes, byte[]>)
        Proxy.newProxyInstance(
            KeyValueStore.class.getClassLoader(),
            new Class<?>[] {KeyValueStore.class},
            (proxy, method, args) -> {
              calls.add(method.getName());
              try {
                return method.invoke(store, args);
              } catch (InvocationTargetException e) {
                throw e.getCause();
              }
            });
  }

  @Test
  void drainsSeekPastReleasedRecordsInsteadOfStartingAtTheFirstKey() {
    // RocksDB keeps a tombstone for every released record until compaction, and all() walks every
    // one of them: a scorer that had seen a few hundred thousand payments spent each 10 ms tick
    // there.
    List<String> calls = new ArrayList<>();
    buffer = new ReorderBuffer(recording(WindowedRoleTest.store("reorder"), calls));
    for (int i = 0; i < 5; i++) {
      buffer.add(record(HopMessage.Kind.PAYMENT, 100 + i, "u" + i), 1_000);
      assertThat(drain(2_000 + i, 50)).containsExactly("u" + i + ":PAYMENT");
    }
    assertThat(drain(3_000, 50)).isEmpty();
    assertThat(calls).filteredOn("all"::equals).hasSizeLessThanOrEqualTo(1);
  }

  @Test
  void aRecordOlderThanEverythingAlreadyReleasedIsStillReleased() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 1_000, "a"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 2_000, "b"), 1_000);
    assertThat(drain(2_000, 50)).containsExactly("a:PAYMENT", "b:PAYMENT");
    buffer.add(record(HopMessage.Kind.PAYMENT, 3_000, "c"), 2_100);
    buffer.add(record(HopMessage.Kind.PAYMENT, 500, "late"), 2_100);
    assertThat(drain(3_000, 50)).containsExactly("late:PAYMENT", "c:PAYMENT");
  }

  @Test
  void aNewBufferReleasesWhatItsStoreAlreadyHolds() { // after a restart, state comes back first
    KeyValueStore<Bytes, byte[]> store = WindowedRoleTest.store("reorder");
    ReorderBuffer before = new ReorderBuffer(store);
    before.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    before.drain(1_010, 50, () -> Long.MAX_VALUE, r -> {}); // b hasn't waited the grace
    before.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_020);
    buffer = new ReorderBuffer(store);
    assertThat(drain(2_000, 50)).containsExactly("a:PAYMENT", "b:PAYMENT");
  }

  @Test
  void theLimitCountsFromTheStartForWhatWaitedThroughAStop() { // however long the scorer was down
    KeyValueStore<Bytes, byte[]> store = WindowedRoleTest.store("reorder");
    ReorderBuffer before = new ReorderBuffer(store);
    before.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_000);
    before.add(record(HopMessage.Kind.EXPECTED, 200, "b"), 1_000);
    before.add(record(HopMessage.Kind.PAYMENT, 300, "c"), 1_000);
    buffer = new ReorderBuffer(store);
    long start = 9_000_000;
    assertThat(drain(start, 50, 0)).isEmpty();
    assertThat(drain(start + ReorderBuffer.LIMIT_MS - 1, 50, 0)).isEmpty();
    assertThat(drain(start + ReorderBuffer.LIMIT_MS, 50, 0)).containsExactly("a:PAYMENT");
    assertThat(drain(start + ReorderBuffer.GIVE_UP_MS - 1, 50, 0)).isEmpty();
    assertThat(drain(start + ReorderBuffer.GIVE_UP_MS, 50, 0)).containsExactly("c:PAYMENT");
  }
}
