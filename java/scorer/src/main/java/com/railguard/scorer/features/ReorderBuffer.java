package com.railguard.scorer.features;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;
import java.util.function.LongSupplier;
import org.apache.kafka.common.header.Header;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

/**
 * Puts each hop's input back into event-time order (ADR-010, option 2). Several upstream tasks
 * write to one hop partition, and each one's records become visible only when it commits, so
 * payments to a busy account arrive out of order. Records wait here, keyed by (event time, UETR,
 * kind) with a payment before its own activity record, and leave in that order once every fan-out
 * task has reported a later time (ADR-018), or once the earliest has waited the grace and a task
 * that hasn't reported has nothing left to read. At hop 2 an EXPECTED record keeps the place of a
 * payment that hop 1 still has, and nothing after it leaves before that payment has come. A record
 * that arrives after later ones have left is still processed, out of order, and the window state
 * counts it as late.
 */
public final class ReorderBuffer {

  /**
   * Once it has come, the next record in the order waits no longer: a task can be down for good.
   */
  public static final long LIMIT_MS = 60_000;

  /**
   * An expected payment is given up after this long. With a million payments queued, hop 1 can hold
   * one for over two minutes. Once nothing from before it is unread, any other record leaves by
   * then too: a payment dated far ahead is never the next in the order while others flow.
   */
  static final long GIVE_UP_MS = 10 * LIMIT_MS;

  /** How often a drain looks past the first record that has to wait. */
  static final long LOOK_PAST_MS = 60_000;

  /**
   * After a long queue everything can be free to leave at once, but a drain is part of one
   * transaction, and the broker cancels a transaction that takes 10 s.
   */
  private static final int MOST_AT_ONCE = 1_000;

  private final KeyValueStore<Bytes, byte[]> store;

  /**
   * Every waiting key is at or after floor, so a drain seeks there instead of to the store's first
   * key: RocksDB keeps a tombstone for each released record until compaction, and seeking to the
   * first key walks all of them. Null with scanned set means nothing waits. Unknown (scanned unset)
   * until the first drain, because a restarted task gets its waiting records back from the store.
   */
  private Bytes floor;

  private boolean scanned;

  /** The first drain. The limit counts from here for records that waited through a stop. */
  private long startedMs;

  private long lookedPastMs;

  /**
   * Each fan-out task's latest report. Not stored: after a restart, records wait until every task
   * has reported again or has nothing left to read.
   */
  private final Map<String, Long> progress = new HashMap<>();

  private int senders = Integer.MAX_VALUE;

  public ReorderBuffer(KeyValueStore<Bytes, byte[]> store) {
    this.store = store;
  }

  /** Takes a report from sender, "task/tasks": what it sends from now on is at or after eventMs. */
  public void progress(String sender, long eventMs) {
    if (eventMs == Long.MIN_VALUE) {
      return; // the sender has only started
    }
    progress.put(sender, eventMs);
    senders = Integer.parseInt(sender.substring(sender.indexOf('/') + 1));
  }

  /** The time before which every record is here; the minimum until every sender has reported. */
  long complete() {
    return progress.size() < senders ? Long.MIN_VALUE : Collections.min(progress.values());
  }

  public void add(Record<String, HopMessage> record, long arrivedMs) {
    HopMessage m = record.value();
    byte[] uetr = m.uetr().getBytes(StandardCharsets.UTF_8);
    boolean expected = m.kind() == HopMessage.Kind.EXPECTED;
    byte kind = (byte) (expected || m.kind() == HopMessage.Kind.PAYMENT ? 0 : 1);
    byte[] key =
        ByteBuffer.allocate(9 + uetr.length).putLong(m.eventMs()).put(uetr).put(kind).array();
    Bytes k = Bytes.wrap(key);
    if (expected) {
      store.put(k, ByteBuffer.allocate(Long.BYTES).putLong(arrivedMs).array());
    } else {
      byte[] place = store.get(k); // an expected payment has waited here since it was announced
      store.put(k, encode(record, place == null ? arrivedMs : ByteBuffer.wrap(place).getLong()));
    }
    if (scanned && (floor == null || k.compareTo(floor) < 0)) {
      floor = k;
    }
  }

  /**
   * Hands records to handler in key order, as long as the earliest left is from before {@link
   * #complete()}, or has waited graceMs and arrived by readUntil ({@link Backlog}), or has waited
   * the limit; stops at the first that none of these holds for, so a late arrival holds back the
   * records after it. So does an expected payment, until it comes or is given up.
   */
  public void drain(
      long nowMs,
      long graceMs,
      LongSupplier readUntil,
      Consumer<Record<String, HopMessage>> handler) {
    if (scanned && floor == null) {
      return;
    }
    if (!scanned) {
      startedMs = nowMs;
    }
    long complete = complete();
    long read = readUntil.getAsLong();
    long waitedEnough = Math.min(nowMs - graceMs, read);
    waitedEnough = Math.max(waitedEnough, arrivedBy(nowMs, Math.max(graceMs, LIMIT_MS)));
    long givenUp = arrivedBy(nowMs, Math.max(2 * graceMs, GIVE_UP_MS));
    boolean lookPast = givenUp > Long.MIN_VALUE && nowMs - lookedPastMs >= LOOK_PAST_MS;
    if (lookPast) {
      lookedPastMs = nowMs;
    }
    List<KeyValue<Bytes, byte[]>> ready = new ArrayList<>();
    Bytes stop = null;
    try (KeyValueIterator<Bytes, byte[]> it = scanned ? store.range(floor, null) : store.all()) {
      while (it.hasNext()) {
        KeyValue<Bytes, byte[]> kv = it.next();
        long arrivedMs = ByteBuffer.wrap(kv.value).getLong();
        boolean waits;
        if (onlyExpected(kv)) {
          waits = stop != null || arrivedMs > givenUp; // only the next one holds others back
        } else if (stop == null) {
          waits = arrivedMs > waitedEnough && ByteBuffer.wrap(kv.key.get()).getLong() >= complete;
        } else {
          waits = arrivedMs > Math.min(givenUp, read); // in a long queue, everything is this old
        }
        if (!waits && ready.size() < MOST_AT_ONCE) {
          ready.add(kv);
          continue;
        }
        if (stop == null) {
          stop = kv.key;
        }
        if (!lookPast || ready.size() == MOST_AT_ONCE) {
          break;
        }
      }
    }
    scanned = true;
    floor = stop;
    for (KeyValue<Bytes, byte[]> kv : ready) {
      store.delete(kv.key);
      if (!onlyExpected(kv)) {
        handler.accept(decode(kv.value));
      }
    }
  }

  /** What arrived by this time has waited for limitMs, which counts from the start after a stop. */
  private long arrivedBy(long nowMs, long limitMs) {
    return nowMs - startedMs >= limitMs ? nowMs - limitMs : Long.MIN_VALUE;
  }

  /** Whether the payment itself has yet to come: all there is of it is when it was announced. */
  private static boolean onlyExpected(KeyValue<Bytes, byte[]> kv) {
    return kv.value.length == Long.BYTES;
  }

  private static byte[] encode(Record<String, HopMessage> record, long arrivedMs) {
    byte[] key = record.key().getBytes(StandardCharsets.UTF_8);
    byte[] value = HopMessage.SERDE.serializer().serialize("", record.value());
    List<byte[]> headers = new ArrayList<>();
    int size = 8 + 8 + 4 + key.length + 4 + value.length + 4;
    for (Header h : record.headers()) {
      byte[] name = h.key().getBytes(StandardCharsets.UTF_8);
      byte[] v = h.value() == null ? new byte[0] : h.value();
      headers.add(name);
      headers.add(v);
      size += 8 + name.length + v.length;
    }
    ByteBuffer out = ByteBuffer.allocate(size);
    out.putLong(arrivedMs).putLong(record.timestamp());
    out.putInt(key.length).put(key).putInt(value.length).put(value);
    out.putInt(headers.size() / 2);
    for (byte[] part : headers) {
      out.putInt(part.length).put(part);
    }
    return out.array();
  }

  private static Record<String, HopMessage> decode(byte[] bytes) {
    ByteBuffer in = ByteBuffer.wrap(bytes);
    in.getLong(); // arrival time, used only to decide when to release
    long timestamp = in.getLong();
    String key = new String(take(in), StandardCharsets.UTF_8);
    HopMessage value = HopMessage.SERDE.deserializer().deserialize("", take(in));
    RecordHeaders headers = new RecordHeaders();
    int count = in.getInt();
    for (int i = 0; i < count; i++) {
      headers.add(new String(take(in), StandardCharsets.UTF_8), take(in));
    }
    return new Record<>(key, value, timestamp, headers);
  }

  private static byte[] take(ByteBuffer in) {
    byte[] out = new byte[in.getInt()];
    in.get(out);
    return out;
  }
}
