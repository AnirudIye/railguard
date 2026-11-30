package com.railguard.scorer.rules;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.ingest.PaymentEvent;
import java.io.ByteArrayInputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;

class RuleSetTest {

  private static RuleSet shipped() {
    InputStream yaml = RuleSetTest.class.getResourceAsStream("/contracts/rules/rules.v1.yaml");
    return RuleSet.load(yaml);
  }

  static PaymentEvent payment(long cents) {
    return new PaymentEvent(
        "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
        "RGSIM-20270104-00000001",
        "E2E-0000000001",
        "INSTR-0000000001",
        "TX-0000000001",
        "2027-01-04T08:15:02.120Z",
        cents,
        "CAD",
        "CA-905-000000012345",
        "905",
        "SIM PERSON 12345",
        "CA-911-000000067890",
        "911",
        "SIM PERSON 67890",
        null);
  }

  @Test
  void r000FiresAtTenThousandDollars() {
    assertThat(shipped().evaluate(payment(1_000_000))).extracting(Rule::id).containsExactly("R000");
  }

  @Test
  void r000DoesNotFireOneCentBelowThreshold() {
    assertThat(shipped().evaluate(payment(999_999))).isEmpty();
  }

  @Test
  void heldDecisionCarriesRuleReasonAndNoModelFields() {
    PaymentEvent e = payment(1_250_000);
    Decision d = Decision.rulesOnly(e, shipped().evaluate(e), 42L);
    assertThat(d.decision()).isEqualTo(Decision.Outcome.HOLD);
    assertThat(d.rulesFired()).containsExactly("R000");
    assertThat(d.reasons()).containsExactly("AMOUNT_HIGH");
    assertThat(d.mode()).isEqualTo(Decision.Mode.RULES_ONLY);
    assertThat(d.score()).isNull();
    assertThat(d.modelVersion()).isNull();
    assertThat(d.features()).isEmpty();
    assertThat(d.eventTime()).isEqualTo(e.createdAt());
    assertThat(d.amountCents()).isEqualTo(1_250_000L);
    assertThat(d.decidedAtWall()).isEqualTo(42L);
  }

  @Test
  void allowDecisionHasNoRulesOrReasons() {
    PaymentEvent e = payment(5_000);
    Decision d = Decision.rulesOnly(e, shipped().evaluate(e), 42L);
    assertThat(d.decision()).isEqualTo(Decision.Outcome.ALLOW);
    assertThat(d.rulesFired()).isEmpty();
    assertThat(d.reasons()).isEmpty();
  }

  @Test
  void ruleFileMissingItsThresholdIsRejectedNotDefaultedToZero() {
    String yaml =
        """
        version: v1
        rules:
          - id: R000
            outcome: HOLD
            code: AMOUNT_HIGH
        """;
    assertThatThrownBy(
            () -> RuleSet.load(new ByteArrayInputStream(yaml.getBytes(StandardCharsets.UTF_8))))
        .isInstanceOf(IllegalArgumentException.class);
  }

  @Test
  void ruleFileWithUnknownKeyIsRejected() {
    String yaml =
        """
        version: v1
        rules:
          - id: R000
            outcome: HOLD
            code: AMOUNT_HIGH
            amount_cents_gte: 1
            amount_cents_lte: 5
        """;
    assertThatThrownBy(
            () -> RuleSet.load(new ByteArrayInputStream(yaml.getBytes(StandardCharsets.UTF_8))))
        .isInstanceOf(IllegalArgumentException.class);
  }
}
