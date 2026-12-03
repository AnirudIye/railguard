package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.apache.kafka.streams.processor.api.Record;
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
    released.clear();
    buffer.drain(now, grace, released::add);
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
  void aYoungRecordAtTheHeadHoldsBackLaterOnes() {
    buffer.add(record(HopMessage.Kind.PAYMENT, 200, "b"), 1_000);
    buffer.add(record(HopMessage.Kind.PAYMENT, 100, "a"), 1_040); // arrives late, sorts first
    assertThat(drain(1_060, 50)).isEmpty();
    assertThat(drain(1_090, 50)).containsExactly("a:PAYMENT", "b:PAYMENT");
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
}
