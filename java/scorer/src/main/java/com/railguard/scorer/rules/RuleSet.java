package com.railguard.scorer.rules;

import com.railguard.scorer.ingest.PaymentEvent;
import java.io.InputStream;
import java.util.List;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.dataformat.yaml.YAMLMapper;

/** The rules from rules.v1.yaml, evaluated in file order. */
public final class RuleSet {

  // Strict: a missing or misspelled key must fail, never default a threshold to 0.
  private static final YAMLMapper YAML =
      YAMLMapper.builder()
          .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
          .enable(DeserializationFeature.FAIL_ON_MISSING_CREATOR_PROPERTIES)
          .enable(DeserializationFeature.FAIL_ON_NULL_CREATOR_PROPERTIES)
          .build();

  private record RulesFile(String version, List<Rule> rules) {}

  private final List<Rule> rules;

  private RuleSet(List<Rule> rules) {
    this.rules = List.copyOf(rules);
  }

  /** Parses a rules file; throws IllegalArgumentException if it is malformed or incomplete. */
  public static RuleSet load(InputStream yaml) {
    try {
      return new RuleSet(YAML.readValue(yaml, RulesFile.class).rules());
    } catch (JacksonException e) {
      throw new IllegalArgumentException("invalid rules file: " + e.getOriginalMessage(), e);
    }
  }

  /** The rules that fire for this payment, in file order. */
  public List<Rule> evaluate(PaymentEvent event) {
    return rules.stream().filter(r -> r.matches(event)).toList();
  }
}
