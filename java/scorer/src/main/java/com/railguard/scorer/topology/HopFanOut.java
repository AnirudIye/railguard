package com.railguard.scorer.topology;

import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.ingest.PaymentEvent;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;

/**
 * Feeds hop 1 (M4 plan D1): the payment keyed by its creditor, then the debtor's OUTFLOW keyed by
 * the debtor. Payment first, so a payment to oneself never counts its own outflow.
 */
final class HopFanOut implements Processor<String, PaymentEvent, String, HopMessage> {

  private ProcessorContext<String, HopMessage> context;

  @Override
  public void init(ProcessorContext<String, HopMessage> context) {
    this.context = context;
  }

  @Override
  public void process(Record<String, PaymentEvent> record) {
    PaymentEvent e = record.value();
    context.forward(record.withKey(e.creditorAccount()).withValue(HopMessage.payment(e)));
    context.forward(record.withKey(e.debtorAccount()).withValue(HopMessage.outflow(e)));
  }
}
