package com.railguard.scorer.rules;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.ingest.PaymentEvent;
import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class RuleSetTest {

  private static final JsonMapper JSON = JsonMapper.builder().build();

  private static RuleSet shipped() {
    InputStream yaml = RuleSetTest.class.getResourceAsStream("/contracts/rules/rules.v1.yaml");
    return RuleSet.load(yaml);
  }

  private static RuleSet parse(String yaml) {
    return RuleSet.load(new ByteArrayInputStream(yaml.getBytes(StandardCharsets.UTF_8)));
  }

  private static RuleInputs rulesOnly(long cents) {
    return new RuleInputs(cents, Decision.Mode.RULES_ONLY, null);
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

  /** contracts/samples/rules_cases.jsonl, the table the Python rules also run. */
  static Stream<JsonNode> parityCases() throws IOException {
    try (InputStream in =
            RuleSetTest.class.getResourceAsStream("/contracts/samples/rules_cases.jsonl");
        BufferedReader lines =
            new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
      return lines.lines().map(JSON::readTree).toList().stream();
    }
  }

  @ParameterizedTest(name = "{0}")
  @MethodSource("parityCases")
  void shippedRulesMatchTheParityTable(JsonNode c) {
    Map<String, Double> features = null;
    if (!c.get("features").isNull()) {
      features = new LinkedHashMap<>();
      for (Map.Entry<String, JsonNode> f : c.get("features").properties()) {
        features.put(f.getKey(), f.getValue().doubleValue());
      }
    }
    RuleInputs in =
        new RuleInputs(
            c.get("amount_cents").longValue(),
            Decision.Mode.valueOf(c.get("mode").asString()),
            features);
    List<String> want = c.get("fired").values().stream().map(JsonNode::asString).toList();
    assertThat(shipped().evaluate(in))
        .extracting(Rule::id)
        .as(c.get("name").asString())
        .containsExactlyElementsOf(want);
  }

  @Test
  void withoutFeaturesOnlyTheFailSafeRuleCanFire() {
    // R000, the M1 skeleton rule, is retired (M4): $10,000 alone no longer holds in MODEL mode.
    assertThat(shipped().evaluate(rulesOnly(1_000_000)))
        .extracting(Rule::id)
        .containsExactly("R005");
    assertThat(shipped().evaluate(new RuleInputs(1_000_000, Decision.Mode.MODEL, null))).isEmpty();
  }

  @Test
  void r005HoldsFromThreeThousandDollarsInRulesOnlyMode() {
    assertThat(shipped().evaluate(rulesOnly(300_000))).extracting(Rule::id).containsExactly("R005");
    assertThat(shipped().evaluate(rulesOnly(299_999))).isEmpty();
  }

  @Test
  void heldDecisionCarriesRuleReasonsAndNoModelFields() {
    PaymentEvent e = payment(1_250_000);
    Decision d = Decision.rulesOnly(e, shipped().evaluate(rulesOnly(e.amountCents())), 42L);
    assertThat(d.decision()).isEqualTo(Decision.Outcome.HOLD);
    assertThat(d.rulesFired()).containsExactly("R005");
    assertThat(d.reasons()).containsExactly("FAIL_SAFE_REVIEW");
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
    Decision d = Decision.rulesOnly(e, shipped().evaluate(rulesOnly(e.amountCents())), 42L);
    assertThat(d.decision()).isEqualTo(Decision.Outcome.ALLOW);
    assertThat(d.rulesFired()).isEmpty();
    assertThat(d.reasons()).isEmpty();
  }

  private static String file(String rule) {
    return "version: v1\nrules:\n  - id: R900\n    role: skeleton\n    outcome: HOLD\n"
        + "    code: AMOUNT_HIGH\n"
        + rule;
  }

  @Test
  void wellFormedFileLoads() {
    RuleSet rules = parse(file("    when:\n      - {input: amount_cents, gte: 1000000}\n"));
    assertThat(rules.evaluate(rulesOnly(1_000_000))).extracting(Rule::id).containsExactly("R900");
    assertThat(rules.evaluate(rulesOnly(999_999))).isEmpty();
  }

  @Test
  void ruleWithoutConditionsIsRejectedNotTreatedAsAlwaysFiring() {
    assertThatThrownBy(() -> parse(file("    when: []\n")))
        .isInstanceOf(IllegalArgumentException.class);
    assertThatThrownBy(() -> parse(file(""))).isInstanceOf(IllegalArgumentException.class);
  }

  @Test
  void ruleFileWithUnknownKeyIsRejected() {
    String rule =
        """
            amount_cents_gte: 1
            when:
              - {input: amount_cents, gte: 1}
        """;
    assertThatThrownBy(() -> parse(file(rule))).isInstanceOf(IllegalArgumentException.class);
  }

  @ParameterizedTest
  @ValueSource(
      strings = {
        "{input: amount_cents, gte: 1, lte: 5}",
        "{input: amount_cents}",
        "{input: amount_cents, ge: 1}",
        "{input: dbt_shoe_size, gte: 1}",
        "{input: mode, gte: MODEL}",
        "{input: mode, eq: SHADOW}",
        "{input: amount_cents, gte: '5000'}",
        "{input: dbt_new_payee, eq: true}",
      })
  void malformedConditionIsRejected(String condition) {
    assertThatThrownBy(() -> parse(file("    when:\n      - " + condition + "\n")))
        .isInstanceOf(IllegalArgumentException.class);
  }
}
