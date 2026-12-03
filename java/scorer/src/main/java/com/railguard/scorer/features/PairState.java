package com.railguard.scorer.features;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.List;

/** One debtor-creditor pair (M4 plan D2): its payment times within 90 days, and its last one. */
record PairState(long last, List<Long> times) {

  /** The times at or after since (the 90-day window's inclusive lower edge). */
  PairState since(long since) {
    return new PairState(last, times.stream().filter(t -> t >= since).toList());
  }

  PairState paid(long t) {
    List<Long> next = new ArrayList<>(times);
    next.add(t);
    return new PairState(Math.max(last, t), next);
  }

  byte[] toBytes() {
    ByteBuffer out = ByteBuffer.allocate(12 + 8 * times.size());
    out.putLong(last).putInt(times.size());
    times.forEach(out::putLong);
    return out.array();
  }

  static PairState fromBytes(byte[] b) {
    ByteBuffer in = ByteBuffer.wrap(b);
    long last = in.getLong();
    int n = in.getInt();
    List<Long> times = new ArrayList<>(n);
    for (int i = 0; i < n; i++) {
      times.add(in.getLong());
    }
    return new PairState(last, times);
  }
}
