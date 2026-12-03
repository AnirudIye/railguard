package com.railguard.scorer.decision;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.decision.Decision.Outcome;
import org.junit.jupiter.api.Test;

/** The model's outcome from its calibrated score, and the most severe outcome wins (spec 8.6). */
class DecisionPolicyTest {

  @Test
  void aScoreExactlyAtTHoldHoldsAndJustBelowAllows() {
    assertThat(DecisionPolicy.modelOutcome(0.4255, 0.4255, null)).isEqualTo(Outcome.HOLD);
    assertThat(DecisionPolicy.modelOutcome(Math.nextDown(0.4255), 0.4255, null))
        .isEqualTo(Outcome.ALLOW);
  }

  @Test
  void aNullTBlockNeverBlocks() {
    assertThat(DecisionPolicy.modelOutcome(1.0, 0.4, null)).isEqualTo(Outcome.HOLD);
    assertThat(DecisionPolicy.modelOutcome(0.95, 0.4, 0.95)).isEqualTo(Outcome.BLOCK);
    assertThat(DecisionPolicy.modelOutcome(0.94, 0.4, 0.95)).isEqualTo(Outcome.HOLD);
  }

  @Test
  void theMostSevereOutcomeWins() {
    assertThat(DecisionPolicy.mostSevere(Outcome.BLOCK, Outcome.HOLD)).isEqualTo(Outcome.BLOCK);
    assertThat(DecisionPolicy.mostSevere(Outcome.ALLOW, Outcome.HOLD)).isEqualTo(Outcome.HOLD);
    assertThat(DecisionPolicy.mostSevere(Outcome.ALLOW, Outcome.ALLOW)).isEqualTo(Outcome.ALLOW);
  }
}
