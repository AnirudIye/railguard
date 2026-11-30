package com.railguard.scorer.rules;

import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.ingest.PaymentEvent;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/**
 * One rule from contracts/rules/rules.v1.yaml (spec 9.6). M1 rules have a single amount condition;
 * M4 adds the feature-based conditions of R001-R004.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record Rule(String id, Decision.Outcome outcome, String code, long amountCentsGte) {

  boolean matches(PaymentEvent event) {
    return event.amountCents() >= amountCentsGte;
  }
}
