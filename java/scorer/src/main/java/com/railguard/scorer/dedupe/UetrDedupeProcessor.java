package com.railguard.scorer.dedupe;

import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.topology.StageTimers;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.processor.Cancellable;
import org.apache.kafka.streams.processor.PunctuationType;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

/**
 * Drops any payment whose UETR was already seen in the retention window (spec 9.3, ADR-008). The
 * store maps UETR to event time. Once a simulated day a punctuator evicts entries older than the
 * retention, so the store stays bounded and its changelog is compact-only (no windowed store, plan
 * gap G5). It reads the whole store on the stream thread, and a replay passes an hour in seconds,
 * so not more often.
 */
public final class UetrDedupeProcessor
    implements Processor<String, PaymentEvent, String, PaymentEvent> {

  private final Timer stageTimer;

  private final String storeName;
  private final long retentionMs;
  private final Counter duplicates;
  private final Timer evictionTimer;
  private final AtomicLong entriesKept;
  private long lastKept; // this task's share of entriesKept
  private ProcessorContext<String, PaymentEvent> context;
  private KeyValueStore<String, Long> seen;
  private Cancellable scan;

  /**
   * entriesKept is shared by every task's processor, so the gauge sums the stores on this instance:
   * each scan adds the change in its own count.
   */
  public UetrDedupeProcessor(
      String storeName, Duration retention, MeterRegistry meters, AtomicLong entriesKept) {
    this.entriesKept = entriesKept;
    this.evictionTimer =
        Timer.builder("railguard_dedupe_eviction")
            .description("Time one dedupe eviction scan takes")
            .publishPercentileHistogram()
            .register(meters);
    this.stageTimer = StageTimers.timer(meters, "dedupe");
    this.storeName = storeName;
    this.retentionMs = retention.toMillis();
    this.duplicates = meters.counter("railguard_duplicates_dropped");
  }

  @Override
  public void init(ProcessorContext<String, PaymentEvent> context) {
    this.context = context;
    this.seen = context.getStateStore(storeName);
    this.scan =
        context.schedule(
            Duration.ofDays(1), PunctuationType.STREAM_TIME, this::evictOlderThanRetention);
  }

  @Override
  public void process(Record<String, PaymentEvent> record) {
    long started = System.nanoTime();
    try {
      String uetr = record.value().uetr();
      if (seen.get(uetr) != null) {
        duplicates.increment();
        return;
      }
      seen.put(uetr, record.timestamp());
      context.forward(record);
    } finally {
      stageTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
    }
  }

  private void evictOlderThanRetention(long streamTimeMs) {
    long started = System.nanoTime();
    long cutoff = streamTimeMs - retentionMs;
    List<String> expired = new ArrayList<>();
    long kept = 0;
    try (KeyValueIterator<String, Long> entries = seen.all()) {
      while (entries.hasNext()) {
        KeyValue<String, Long> entry = entries.next();
        if (entry.value < cutoff) {
          expired.add(entry.key);
        } else {
          kept++;
        }
      }
    }
    expired.forEach(seen::delete);
    entriesKept.addAndGet(kept - lastKept);
    lastKept = kept;
    evictionTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
  }

  /**
   * A closed task (rebalance, thread replacement) takes its share out of the gauge. Kafka Streams
   * may call init on this processor again, and never drops the old scan itself.
   */
  @Override
  public void close() {
    scan.cancel();
    entriesKept.addAndGet(-lastKept);
    lastKept = 0;
  }
}
