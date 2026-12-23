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
 * Feeds both hops (M4 plan D1). Hop 1 gets the payment keyed by its creditor, then the debtor's
 * OUTFLOW keyed by the debtor. Payment first, so a payment to oneself never counts its own outflow.
 * Hop 2 gets the creditor's INFLOW, and word of the payment, which reaches it through hop 1. Each
 * tick it reports the last payment's time to every task of both hops (ADR-018): a partition's
 * payments arrive in event-time order, so nothing earlier follows.
 */
final class HopFanOut implements Processor<String, PaymentEvent, String, HopMessage> {

  static final String TO_HOP1 = "to-hop1";
  static final String TO_HOP2 = "to-hop2";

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
    String debtor = e.debtorAccount();
    String creditor = e.creditorAccount();
    context.forward(record.withKey(creditor).withValue(payment), TO_HOP1);
    context.forward(record.withKey(debtor).withValue(HopMessage.outflow(e)), TO_HOP1);
    context.forward(record.withKey(debtor).withValue(HopMessage.expected(e)), TO_HOP2);
    context.forward(record.withKey(creditor).withValue(HopMessage.inflow(e)), TO_HOP2);
    sent = payment.eventMs();
  }
}
