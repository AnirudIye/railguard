package com.railguard.scorer.features;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;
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
 * kind) with a payment before its own activity record, and leave in that order once the earliest
 * has waited the grace. A record that arrives after later ones have left is still processed, out of
 * order, and the window state counts it as late.
 */
public final class ReorderBuffer {

  private final KeyValueStore<Bytes, byte[]> store;

  public ReorderBuffer(KeyValueStore<Bytes, byte[]> store) {
    this.store = store;
  }

  public void add(Record<String, HopMessage> record, long arrivedMs) {
    HopMessage m = record.value();
    byte[] uetr = m.uetr().getBytes(StandardCharsets.UTF_8);
    byte kind = (byte) (m.kind() == HopMessage.Kind.PAYMENT ? 0 : 1);
    byte[] key =
        ByteBuffer.allocate(9 + uetr.length).putLong(m.eventMs()).put(uetr).put(kind).array();
    store.put(Bytes.wrap(key), encode(record, arrivedMs));
  }

  /**
   * Hands every record to handler in key order, as long as the earliest left has waited graceMs;
   * stops at the first that hasn't, so a late arrival holds back the records after it.
   */
  public void drain(long nowMs, long graceMs, Consumer<Record<String, HopMessage>> handler) {
    List<KeyValue<Bytes, byte[]>> ready = new ArrayList<>();
    try (KeyValueIterator<Bytes, byte[]> it = store.all()) {
      while (it.hasNext()) {
        KeyValue<Bytes, byte[]> kv = it.next();
        if (ByteBuffer.wrap(kv.value).getLong() > nowMs - graceMs) {
          break;
        }
        ready.add(kv);
      }
    }
    for (KeyValue<Bytes, byte[]> kv : ready) {
      store.delete(kv.key);
      handler.accept(decode(kv.value));
    }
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
