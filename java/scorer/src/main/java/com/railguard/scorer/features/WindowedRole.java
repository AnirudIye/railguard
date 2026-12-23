package com.railguard.scorer.features;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

/**
 * Sliding 1-hour and 24-hour summaries of one account's outgoing or incoming payments (M4 plan D2).
 * Each event is stored under its own small key (account, role, time, UETR), and a 48-byte summary
 * keeps the window totals. Advancing to a payment's time subtracts the events that left each
 * window, once each, and deletes those that left the day: constant work per event, even for an
 * account with tens of thousands of payments a day, and every stored value stays small.
 *
 * <p>Exact when events arrive in (time, UETR) order. An event older than the summary's position
 * (possible only across partitions) can't move the window back: the caller gets the current
 * summary, which is approximate, and onLate is told.
 */
public final class WindowedRole {

  /** Whose payments: the account's outgoing (as debtor) or incoming (as creditor). */
  public enum Role {
    OUT((byte) 0),
    IN((byte) 1);

    final byte code; // stored in keys, so it never depends on declaration order

    Role(byte code) {
      this.code = code;
    }
  }

  /** The window totals as of advancedTo; times in epoch ms, money in cents. */
  public record Summary(
      long advancedTo,
      int count1h,
      long sum1hCents,
      int count24h,
      long sum24hCents,
      int distinct24h,
      int newPayees24h,
      long lastMs) {

    static Summary empty(long t) {
      return new Summary(t, 0, 0, 0, 0, 0, 0, Long.MIN_VALUE);
    }

    byte[] toBytes() {
      return ByteBuffer.allocate(48)
          .putLong(advancedTo)
          .putInt(count1h)
          .putLong(sum1hCents)
          .putInt(count24h)
          .putLong(sum24hCents)
          .putInt(distinct24h)
          .putInt(newPayees24h)
          .putLong(lastMs)
          .array();
    }

    static Summary fromBytes(byte[] b) {
      ByteBuffer in = ByteBuffer.wrap(b);
      return new Summary(
          in.getLong(),
          in.getInt(),
          in.getLong(),
          in.getInt(),
          in.getLong(),
          in.getInt(),
          in.getInt(),
          in.getLong());
    }
  }

  private record Event(long cents, boolean newPayee, String counterparty) {
    byte[] toBytes() {
      byte[] cp = counterparty.getBytes(StandardCharsets.UTF_8);
      return ByteBuffer.allocate(9 + cp.length)
          .putLong(cents)
          .put((byte) (newPayee ? 1 : 0))
          .put(cp)
          .array();
    }

    static Event fromBytes(byte[] b) {
      ByteBuffer in = ByteBuffer.wrap(b);
      long cents = in.getLong();
      boolean newPayee = in.get() == 1;
      return new Event(cents, newPayee, new String(b, 9, b.length - 9, StandardCharsets.UTF_8));
    }
  }

  private final KeyValueStore<Bytes, byte[]> events;
  private final KeyValueStore<Bytes, byte[]> summaries;
  private final KeyValueStore<Bytes, byte[]> counterparties;
  private final long hourMs;
  private final long dayMs;
  private final Runnable onLate;

  public WindowedRole(
      KeyValueStore<Bytes, byte[]> events,
      KeyValueStore<Bytes, byte[]> summaries,
      KeyValueStore<Bytes, byte[]> counterparties,
      long hourMs,
      long dayMs,
      Runnable onLate) {
    this.events = events;
    this.summaries = summaries;
    this.counterparties = counterparties;
    this.hourMs = hourMs;
    this.dayMs = dayMs;
    this.onLate = onLate;
  }

  /** The summary of the windows [t - W, t), sliding forward to t first. */
  public Summary advance(String account, Role role, long t) {
    byte[] prefix = prefix(account, role);
    Summary s = read(prefix, t);
    if (t < s.advancedTo()) {
      onLate.run();
      return s;
    }
    int count1h = s.count1h();
    long sum1h = s.sum1hCents();
    // Every stored event in a window is counted, so an empty one has nothing to leave. Skipping its
    // range matters at hop 1: a creditor's empty OUT window sits just before its IN events, and a
    // RocksDB seek there steps over every IN event the day window deleted (ADR-010).
    if (count1h > 0) {
      for (KeyValue<Bytes, byte[]> kv : between(prefix, s.advancedTo() - hourMs, t - hourMs)) {
        count1h--;
        sum1h -= Event.fromBytes(kv.value).cents();
      }
    }
    int count24h = s.count24h();
    long sum24h = s.sum24hCents();
    int distinct = s.distinct24h();
    int newPayees = s.newPayees24h();
    if (count24h > 0) {
      for (KeyValue<Bytes, byte[]> kv : between(prefix, s.advancedTo() - dayMs, t - dayMs)) {
        Event e = Event.fromBytes(kv.value);
        count24h--;
        sum24h -= e.cents();
        newPayees -= e.newPayee() ? 1 : 0;
        distinct -= changeMultiplicity(prefix, e.counterparty(), -1) == 0 ? 1 : 0;
        events.delete(kv.key);
      }
    }
    Summary next =
        new Summary(t, count1h, sum1h, count24h, sum24h, distinct, newPayees, s.lastMs());
    summaries.put(Bytes.wrap(prefix), next.toBytes());
    return next;
  }

  /** Records a payment at time t; call after advance(account, role, t) and reading its features. */
  public void add(
      String account,
      Role role,
      long t,
      String uetr,
      String counterparty,
      long cents,
      boolean newPayee) {
    byte[] prefix = prefix(account, role);
    Summary s = read(prefix, t);
    boolean inDay = t >= s.advancedTo() - dayMs;
    boolean inHour = t >= s.advancedTo() - hourMs;
    if (!inDay) {
      return; // late and already outside every window: it can never be counted
    }
    events.put(eventKey(prefix, t, uetr), new Event(cents, newPayee, counterparty).toBytes());
    boolean firstOfCounterparty = changeMultiplicity(prefix, counterparty, +1) == 1;
    Summary next =
        new Summary(
            s.advancedTo(),
            s.count1h() + (inHour ? 1 : 0),
            s.sum1hCents() + (inHour ? cents : 0),
            s.count24h() + 1,
            s.sum24hCents() + cents,
            s.distinct24h() + (firstOfCounterparty ? 1 : 0),
            s.newPayees24h() + (newPayee ? 1 : 0),
            Math.max(s.lastMs(), t));
    summaries.put(Bytes.wrap(prefix), next.toBytes());
  }

  private Summary read(byte[] prefix, long t) {
    byte[] stored = summaries.get(Bytes.wrap(prefix));
    return stored == null ? Summary.empty(t) : Summary.fromBytes(stored);
  }

  /** The events with lo <= time < hi, read fully before the caller changes the store. */
  private List<KeyValue<Bytes, byte[]>> between(byte[] prefix, long lo, long hi) {
    List<KeyValue<Bytes, byte[]>> out = new ArrayList<>();
    lo = Math.max(lo, 0); // no event is older than 1970, and a negative time sorts last
    if (hi <= lo) {
      return out;
    }
    Bytes from = Bytes.wrap(concat(prefix, ByteBuffer.allocate(8).putLong(lo).array()));
    Bytes to =
        Bytes.wrap(concat(prefix, ByteBuffer.allocate(9).putLong(hi - 1).put((byte) 0xFF).array()));
    try (KeyValueIterator<Bytes, byte[]> it = events.range(from, to)) {
      while (it.hasNext()) {
        out.add(it.next());
      }
    }
    return out;
  }

  /** Adds delta to the counterparty's count in the day window; returns the new count. */
  private int changeMultiplicity(byte[] prefix, String counterparty, int delta) {
    Bytes key = Bytes.wrap(concat(prefix, counterparty.getBytes(StandardCharsets.UTF_8)));
    byte[] stored = counterparties.get(key);
    int count = (stored == null ? 0 : ByteBuffer.wrap(stored).getInt()) + delta;
    if (count <= 0) {
      counterparties.delete(key);
      return 0;
    }
    counterparties.put(key, ByteBuffer.allocate(4).putInt(count).array());
    return count;
  }

  private static byte[] prefix(String account, Role role) {
    byte[] a = account.getBytes(StandardCharsets.UTF_8);
    return ByteBuffer.allocate(a.length + 2).put(a).put((byte) 0).put(role.code).array();
  }

  private static Bytes eventKey(byte[] prefix, long t, String uetr) {
    byte[] u = uetr.getBytes(StandardCharsets.UTF_8);
    return Bytes.wrap(concat(prefix, ByteBuffer.allocate(8 + u.length).putLong(t).put(u).array()));
  }

  private static byte[] concat(byte[] a, byte[] b) {
    byte[] out = new byte[a.length + b.length];
    System.arraycopy(a, 0, out, 0, a.length);
    System.arraycopy(b, 0, out, a.length, b.length);
    return out;
  }
}
