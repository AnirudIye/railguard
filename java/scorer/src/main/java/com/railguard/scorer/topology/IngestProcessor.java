package com.railguard.scorer.topology;

import com.railguard.scorer.ingest.DlqRecord;
import com.railguard.scorer.ingest.ErrorCode;
import com.railguard.scorer.ingest.IngestResult;
import com.railguard.scorer.ingest.IngestService;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.processor.api.RecordMetadata;

/**
 * Validates and parses each inbound message. Valid payments go on to dedupe keyed by UETR;
 * everything else goes to the DLQ with its error code. Never throws on bad input.
 */
final class IngestProcessor implements Processor<String, byte[], String, Object> {

  private final Timer stageTimer;

  private final IngestService ingest;
  private final LongSupplier wallClock;
  private final MeterRegistry meters;
  private ProcessorContext<String, Object> context;

  IngestProcessor(IngestService ingest, LongSupplier wallClock, MeterRegistry meters) {
    this.stageTimer = StageTimers.timer(meters, "parse");
    this.ingest = ingest;
    this.wallClock = wallClock;
    this.meters = meters;
    // Every code at 0 from the start: rate() never counts a series' first sample.
    for (ErrorCode code : ErrorCode.values()) {
      meters.counter("railguard_dlq_records", "code", code.name());
    }
  }

  @Override
  public void init(ProcessorContext<String, Object> context) {
    this.context = context;
  }

  @Override
  public void process(Record<String, byte[]> record) {
    long started = System.nanoTime();
    try {
      switch (ingest.ingest(record.value())) {
        case IngestResult.Ok ok ->
            context.forward(
                record.withKey(ok.event().uetr()).withValue(ok.event()), ScorerTopology.DEDUPE);
        case IngestResult.Rejected rejected -> {
          RecordMetadata source = context.recordMetadata().orElseThrow();
          DlqRecord dlq =
              DlqRecord.of(
                  wallClock.getAsLong(),
                  rejected.code(),
                  rejected.detail(),
                  rejected.rawLossy(),
                  source.partition(),
                  source.offset());
          meters.counter("railguard_dlq_records", "code", rejected.code().name()).increment();
          String key = record.key() == null ? "unknown" : record.key();
          context.forward(record.withKey(key).withValue(Json.bytes(dlq)), ScorerTopology.DLQ);
        }
      }
    } finally {
      stageTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
    }
  }
}
