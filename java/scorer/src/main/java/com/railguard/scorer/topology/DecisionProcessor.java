package com.railguard.scorer.topology;

import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.features.FeatureVector;
import com.railguard.scorer.features.FeaturedPayment;
import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.rules.RuleInputs;
import com.railguard.scorer.rules.RuleSet;
import java.util.function.LongSupplier;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;

/** Applies the rules to a featured payment and emits decision.v1 JSON keyed by UETR. */
final class DecisionProcessor implements Processor<String, FeaturedPayment, String, byte[]> {

  private final RuleSet rules;
  private final LongSupplier wallClock;
  private ProcessorContext<String, byte[]> context;

  DecisionProcessor(RuleSet rules, LongSupplier wallClock) {
    this.rules = rules;
    this.wallClock = wallClock;
  }

  @Override
  public void init(ProcessorContext<String, byte[]> context) {
    this.context = context;
  }

  @Override
  public void process(Record<String, FeaturedPayment> record) {
    PaymentEvent event = record.value().event();
    FeatureVector features = record.value().features();
    RuleInputs in = new RuleInputs(event.amountCents(), Decision.Mode.RULES_ONLY, features.asMap());
    Decision decision =
        Decision.rulesOnly(
            event, rules.evaluate(in), wallClock.getAsLong(), features.asList(), "v1");
    context.forward(record.withKey(event.uetr()).withValue(Json.bytes(decision)));
  }
}
