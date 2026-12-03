package com.railguard.scorer.rules;

import com.railguard.scorer.decision.Decision;

/** One condition of a rule (plan D4). It doesn't hold when its input isn't available. */
public sealed interface Condition permits Condition.ModeIs, Condition.Compare {

  String SHARE = "amount_share_of_inflow_1h";

  /** Relative slack for the derived share (rules.v1.yaml); Python's rules.SHARE_TOLERANCE. */
  double SHARE_TOLERANCE = 1e-9;

  boolean holds(RuleInputs in);

  /** {input: mode, eq: MODEL | RULES_ONLY}. */
  record ModeIs(Decision.Mode mode) implements Condition {
    @Override
    public boolean holds(RuleInputs in) {
      return in.mode() == mode;
    }
  }

  /** A numeric input (amount_cents, a feature, or the inflow share) against a number. */
  record Compare(String input, Op op, double value) implements Condition {
    @Override
    public boolean holds(RuleInputs in) {
      Double actual = actual(in);
      if (actual == null) {
        return false;
      }
      return input.equals(SHARE) ? op.testWithin(actual, value) : op.test(actual, value);
    }

    private Double actual(RuleInputs in) {
      if (input.equals("amount_cents")) {
        return (double) in.amountCents();
      }
      if (in.features() == null) {
        return null;
      }
      if (input.equals(SHARE)) {
        double inflowDollars = Math.expm1(in.features().get("dbt_in_sum_log_1h"));
        return inflowDollars > 0 ? in.amountCents() / (inflowDollars * 100) : null;
      }
      return in.features().get(input);
    }
  }

  /** The comparators a condition may use, by their YAML key. */
  enum Op {
    EQ,
    LT,
    LTE,
    GT,
    GTE;

    boolean test(double actual, double value) {
      return switch (this) {
        case EQ -> actual == value;
        case LT -> actual < value;
        case LTE -> actual <= value;
        case GT -> actual > value;
        case GTE -> actual >= value;
      };
    }

    /** As test, but anything within SHARE_TOLERANCE of the threshold counts as on it. */
    boolean testWithin(double actual, double value) {
      double slack = SHARE_TOLERANCE * Math.abs(value);
      return switch (this) {
        case EQ -> Math.abs(actual - value) <= slack;
        case LT -> actual < value - slack;
        case LTE -> actual <= value + slack;
        case GT -> actual > value + slack;
        case GTE -> actual >= value - slack;
      };
    }
  }
}
