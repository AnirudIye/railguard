package com.railguard.scorer.topology;

import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.decision.Decision.Outcome;
import com.railguard.scorer.decision.DecisionPolicy;
import com.railguard.scorer.decision.ShadowScore;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.FeatureVector;
import com.railguard.scorer.features.FeaturedPayment;
import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.model.ReasonCodes;
import com.railguard.scorer.rules.Rule;
import com.railguard.scorer.rules.RuleInputs;
import com.railguard.scorer.rules.RuleSet;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;

/**
 * Scores a featured payment and emits decision.v1 keyed by UETR (spec 8.6, 9.3). With a champion
 * loaded: its calibrated score and thresholds, rules R001 to R004 in MODEL mode, the most severe
 * outcome and reason codes. Without one: rules only, R005 included. A shadow model, if loaded,
 * scores the same vector into payments.shadow.v1 and never changes the decision.
 */
final class DecisionProcessor implements Processor<String, FeaturedPayment, String, byte[]> {

  static final String DECISIONS = "decisions";
  static final String SHADOW = "shadow";

  private final RuleSet rules;
  private final LongSupplier wallClock;
  private final ModelHolder holder;
  private final FeatureSpec spec;
  private final Timer scoreTimer;
  private final Timer rulesTimer;
  private final Timer emitTimer;
  private final Timer decideTimer;
  private final Map<Decision.Mode, Map<Outcome, Counter>> decisions =
      new EnumMap<>(Decision.Mode.class);
  private ProcessorContext<String, byte[]> context;

  DecisionProcessor(
      RuleSet rules,
      LongSupplier wallClock,
      ModelHolder holder,
      FeatureSpec spec,
      MeterRegistry meters) {
    this.rules = rules;
    this.wallClock = wallClock;
    this.holder = holder;
    this.spec = spec;
    this.scoreTimer = StageTimers.timer(meters, "score");
    this.rulesTimer = StageTimers.timer(meters, "rules");
    this.emitTimer = StageTimers.timer(meters, "emit");
    this.decideTimer = StageTimers.timer(meters, "decide");
    for (Decision.Mode m : Decision.Mode.values()) {
      Map<Outcome, Counter> byOutcome = new EnumMap<>(Outcome.class);
      for (Outcome o : Outcome.values()) {
        byOutcome.put(
            o,
            Counter.builder("railguard_decisions")
                .description("Decisions by outcome and mode")
                .tag("outcome", o.name())
                .tag("mode", m.name())
                .register(meters));
      }
      decisions.put(m, byOutcome);
    }
  }

  @Override
  public void init(ProcessorContext<String, byte[]> context) {
    this.context = context;
  }

  @Override
  public void process(Record<String, FeaturedPayment> record) {
    PaymentEvent event = record.value().event();
    FeatureVector features = record.value().features();
    long started = System.nanoTime();
    Optional<LoadedModel> champion = holder.champion();
    Decision.Mode mode = champion.isPresent() ? Decision.Mode.MODEL : Decision.Mode.RULES_ONLY;
    List<Rule> fired =
        rulesTimer.record(
            () -> rules.evaluate(new RuleInputs(event.amountCents(), mode, features.asMap())));
    Outcome ruleOutcome =
        fired.stream().map(Rule::outcome).reduce(Outcome.ALLOW, DecisionPolicy::mostSevere);
    Decision decision =
        champion.isPresent()
            ? scoreTimer.record(
                () -> withModel(champion.get(), event, features, fired, ruleOutcome))
            : Decision.rulesOnly(
                event, fired, wallClock.getAsLong(), features.asList(), spec.version());
    decideTimer.record(System.nanoTime() - started, TimeUnit.NANOSECONDS);
    decisions.get(mode).get(decision.decision()).increment();
    emitTimer.record(() -> {
      context.forward(record.withKey(event.uetr()).withValue(Json.bytes(decision)), DECISIONS);
      holder
          .shadow()
          .ifPresent(shadow ->
              context.forward(
                  record
                      .withKey(event.uetr())
                      .withValue(
                          Json.bytes(
                              shadowScore(
                                  shadow, event, features, ruleOutcome, champion, decision))),
                  SHADOW));
    });
  }

  private Decision withModel(
      LoadedModel model,
      PaymentEvent event,
      FeatureVector features,
      List<Rule> fired,
      Outcome ruleOutcome) {
    FeatureVector seen = features.forSpec(model.spec()); // the rules saw v1's (ADR-014)
    double score = model.calibrated(model.raw(seen.asFloats()));
    Outcome own = DecisionPolicy.modelOutcome(score, model.meta().tHold(), model.meta().tBlock());
    Outcome outcome = DecisionPolicy.mostSevere(own, ruleOutcome);
    // A model that would have allowed the payment gives no reason for holding it.
    List<String> reasons =
        outcome == Outcome.ALLOW
            ? List.of()
            : ReasonCodes.join(
                fired.stream().map(Rule::code).toList(),
                own == Outcome.ALLOW ? List.of() : ReasonCodes.ofModel(seen, model));
    return Decision.model(
        event,
        outcome,
        score,
        model.meta().modelName(),
        model.meta().version(),
        fired,
        reasons,
        seen.asList(),
        model.spec().version(),
        wallClock.getAsLong());
  }

  private static ShadowScore shadowScore(
      LoadedModel shadow,
      PaymentEvent event,
      FeatureVector features,
      Outcome ruleOutcome,
      Optional<LoadedModel> champion,
      Decision decision) {
    double score = shadow.calibrated(shadow.raw(features.forSpec(shadow.spec()).asFloats()));
    Outcome would =
        DecisionPolicy.mostSevere(
            DecisionPolicy.modelOutcome(score, shadow.meta().tHold(), shadow.meta().tBlock()),
            ruleOutcome);
    return new ShadowScore(
        event.uetr(),
        event.createdAt(),
        shadow.meta().modelName(),
        shadow.meta().version(),
        score,
        would,
        champion.map(m -> m.meta().version()).orElse(null),
        decision.decision());
  }
}
