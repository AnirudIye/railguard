package com.railguard.scorer.decision;

import com.railguard.scorer.decision.Decision.Outcome;

/**
 * The decision policy (spec 8.6): the model's outcome from its calibrated score (BLOCK at or above
 * t_block when there is one, HOLD at or above t_hold, otherwise ALLOW), and the final decision is
 * the most severe of it and every rule's outcome.
 */
public final class DecisionPolicy {

  private DecisionPolicy() {}

  public static Outcome modelOutcome(double calibrated, double tHold, Double tBlock) {
    if (tBlock != null && calibrated >= tBlock) {
      return Outcome.BLOCK;
    }
    return calibrated >= tHold ? Outcome.HOLD : Outcome.ALLOW;
  }

  public static Outcome mostSevere(Outcome a, Outcome b) {
    return a.compareTo(b) >= 0 ? a : b;
  }
}
