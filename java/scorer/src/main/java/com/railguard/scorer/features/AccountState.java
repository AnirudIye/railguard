package com.railguard.scorer.features;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.List;

/**
 * One account at hop 2 (M4 plan D2): first appearance in any payment, the times of its last payment
 * out and in (Long.MIN_VALUE for none), and its last 50 amounts out in arrival order. First seen is
 * a minimum and the last times are maxima, so they don't depend on arrival order (ADR-010).
 */
record AccountState(long firstSeen, long lastOut, long lastIn, List<Long> last50) {

  static final long NONE = Long.MIN_VALUE;

  static AccountState first(long t) {
    return new AccountState(t, NONE, NONE, List.of());
  }

  /** This account seen at t: first seen is the earliest time seen so far, in any order. */
  AccountState touch(long t) {
    return t < firstSeen ? new AccountState(t, lastOut, lastIn, last50) : this;
  }

  AccountState sent(long t, long cents) {
    List<Long> next = new ArrayList<>(last50);
    next.add(cents);
    if (next.size() > 50) {
      next.remove(0);
    }
    return new AccountState(firstSeen, Math.max(lastOut, t), lastIn, next);
  }

  AccountState received(long t) {
    return new AccountState(firstSeen, lastOut, Math.max(lastIn, t), last50);
  }

  /** The median of the last 50 amounts out, as statistics.median computes it, or NaN under 3. */
  double median() {
    if (last50.size() < 3) {
      return Double.NaN;
    }
    long[] sorted = last50.stream().mapToLong(Long::longValue).sorted().toArray();
    int mid = sorted.length / 2;
    return sorted.length % 2 == 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2.0;
  }

  byte[] toBytes() {
    ByteBuffer out = ByteBuffer.allocate(25 + 8 * last50.size());
    out.putLong(firstSeen).putLong(lastOut).putLong(lastIn).put((byte) last50.size());
    last50.forEach(out::putLong);
    return out.array();
  }

  static AccountState fromBytes(byte[] b) {
    ByteBuffer in = ByteBuffer.wrap(b);
    long firstSeen = in.getLong();
    long lastOut = in.getLong();
    long lastIn = in.getLong();
    int n = in.get();
    List<Long> amounts = new ArrayList<>(n);
    for (int i = 0; i < n; i++) {
      amounts.add(in.getLong());
    }
    return new AccountState(firstSeen, lastOut, lastIn, amounts);
  }
}
