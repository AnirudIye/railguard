package com.railguard.scorer.decision;

import com.railguard.scorer.ingest.PaymentEvent;
import com.railguard.scorer.rules.Rule;
import java.util.Comparator;
import java.util.List;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/**
 * One scorer decision: contract decision.v1 (spec 6.2). Model fields are null in RULES_ONLY mode.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record Decision(
    String uetr,
    String eventTime,
    Outcome decision,
    Double score,
    String modelName,
    Integer modelVersion,
    List<String> rulesFired,
    List<String> reasons,
    List<Double> features,
    String featureSpecVersion,
    String debtorAccount,
    String creditorAccount,
    long amountCents,
    long decidedAtWall,
    Mode mode) {

  /** Declared from least to most severe; the final decision is the most severe (spec 8.6). */
  public enum Outcome {
    ALLOW,
    HOLD,
    BLOCK
  }

  /** Whether a model produced the decision. */
  public enum Mode {
    MODEL,
    RULES_ONLY
  }

  /** A decision made by rules alone, with no model loaded and no features. */
  public static Decision rulesOnly(PaymentEvent event, List<Rule> fired, long decidedAtWall) {
    return rulesOnly(event, fired, decidedAtWall, List.of(), null);
  }

  /** A decision made by rules alone (no model loaded), carrying the features the rules saw. */
  public static Decision rulesOnly(
      PaymentEvent event,
      List<Rule> fired,
      long decidedAtWall,
      List<Double> features,
      String featureSpecVersion) {
    Outcome outcome =
        fired.stream().map(Rule::outcome).max(Comparator.naturalOrder()).orElse(Outcome.ALLOW);
    return new Decision(
        event.uetr(),
        event.createdAt(),
        outcome,
        null,
        null,
        null,
        fired.stream().map(Rule::id).toList(),
        fired.stream().map(Rule::code).distinct().toList(),
        features,
        featureSpecVersion,
        event.debtorAccount(),
        event.creditorAccount(),
        event.amountCents(),
        decidedAtWall,
        Mode.RULES_ONLY);
  }

  /** A decision with the model: score is the calibrated score; reasons are already chosen. */
  public static Decision model(
      PaymentEvent event,
      Outcome outcome,
      double score,
      String modelName,
      int modelVersion,
      List<Rule> fired,
      List<String> reasons,
      List<Double> features,
      String featureSpecVersion,
      long decidedAtWall) {
    return new Decision(
        event.uetr(),
        event.createdAt(),
        outcome,
        score,
        modelName,
        modelVersion,
        fired.stream().map(Rule::id).toList(),
        reasons,
        features,
        featureSpecVersion,
        event.debtorAccount(),
        event.creditorAccount(),
        event.amountCents(),
        decidedAtWall,
        Mode.MODEL);
  }
}
