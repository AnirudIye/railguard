package com.railguard.scorer.topology;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.Progress;
import com.railguard.scorer.ingest.PaymentEvent;
import java.time.Duration;
import org.apache.kafka.streams.processor.Cancellable;
import org.apache.kafka.streams.processor.PunctuationType;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;

/**
 * Feeds hop 1 (M4 plan D1): the payment keyed by its creditor, then the debtor's OUTFLOW keyed by
 * the debtor. Payment first, so a payment to oneself never counts its own outflow. Each tick it
 * reports the last payment's time to every hop 1 task (ADR-018): a partition's payments arrive in
 * event-time order, so nothing earlier follows.
 */
final class HopFanOut implements Processor<String, PaymentEvent, String, HopMessage> {

  private final ScorerProperties.Reorder reorder;
  private final Progress.Partitioner toHop1;
  private ProcessorContext<String, HopMessage> context;
  private long sent;
  private Cancellable tick;

  HopFanOut(ScorerProperties.Reorder reorder, Progress.Partitioner toHop1) {
    this.reorder = reorder;
    this.toHop1 = toHop1;
  }

  @Override
  public void init(ProcessorContext<String, HopMessage> context) {
    this.context = context;
    this.sent = Long.MIN_VALUE; // init runs again after a failed commit, whose sends are undone
    if (reorder.graceMs() > 0) {
      Progress progress = new Progress(context, toHop1);
      tick =
          context.schedule(
              Duration.ofMillis(reorder.tickMs()),
              PunctuationType.WALL_CLOCK_TIME,
              now -> progress.report(sent));
    }
  }

  /** Kafka Streams may call init on this processor again, and never drops the old tick itself. */
  @Override
  public void close() {
    if (tick != null) {
      tick.cancel();
    }
  }

  @Override
  public void process(Record<String, PaymentEvent> record) {
    PaymentEvent e = record.value();
    HopMessage payment = HopMessage.payment(e);
    context.forward(record.withKey(e.creditorAccount()).withValue(payment));
    context.forward(record.withKey(e.debtorAccount()).withValue(HopMessage.outflow(e)));
    sent = payment.eventMs();
  }
}
