package com.railguard.scorer.dedupe;

import com.railguard.scorer.ingest.PaymentEvent;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.processor.PunctuationType;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

/**
 * Drops any payment whose UETR was already seen in the retention window (spec 9.3, ADR-008). The
 * store maps UETR to event time. A punctuator on stream time evicts entries older than the
 * retention, so the store stays bounded and its changelog is compact-only (no windowed store, plan
 * gap G5).
 */
public final class UetrDedupeProcessor
    implements Processor<String, PaymentEvent, String, PaymentEvent> {

  private final String storeName;
  private final long retentionMs;
  private final Counter duplicates;
  private ProcessorContext<String, PaymentEvent> context;
  private KeyValueStore<String, Long> seen;

  public UetrDedupeProcessor(String storeName, Duration retention, MeterRegistry meters) {
    this.storeName = storeName;
    this.retentionMs = retention.toMillis();
    this.duplicates = meters.counter("railguard_duplicates_dropped");
  }

  @Override
  public void init(ProcessorContext<String, PaymentEvent> context) {
    this.context = context;
    this.seen = context.getStateStore(storeName);
    context.schedule(
        Duration.ofHours(1), PunctuationType.STREAM_TIME, this::evictOlderThanRetention);
  }

  @Override
  public void process(Record<String, PaymentEvent> record) {
    String uetr = record.value().uetr();
    if (seen.get(uetr) != null) {
      duplicates.increment();
      return;
    }
    seen.put(uetr, record.timestamp());
    context.forward(record);
  }

  private void evictOlderThanRetention(long streamTimeMs) {
    long cutoff = streamTimeMs - retentionMs;
    List<String> expired = new ArrayList<>();
    try (KeyValueIterator<String, Long> entries = seen.all()) {
      while (entries.hasNext()) {
        KeyValue<String, Long> entry = entries.next();
        if (entry.value < cutoff) {
          expired.add(entry.key);
        }
      }
    }
    expired.forEach(seen::delete);
  }
}
