package com.railguard.scorer.rules;

import com.railguard.scorer.decision.Decision;
import java.util.List;

/** One rule from contracts/rules/rules.v1.yaml (spec 9.6): fires when every condition holds. */
public record Rule(
    String id, Role role, Decision.Outcome outcome, String code, List<Condition> when) {

  /** Why a rule exists: the M1 skeleton, a fraud rule (the baseline), or the ADR-012 fail-safe. */
  public enum Role {
    SKELETON,
    FRAUD,
    FAIL_SAFE
  }

  public Rule {
    when = List.copyOf(when);
  }

  boolean matches(RuleInputs in) {
    return when.stream().allMatch(c -> c.holds(in));
  }
}
