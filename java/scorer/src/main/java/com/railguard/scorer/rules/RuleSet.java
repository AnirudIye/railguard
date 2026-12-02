package com.railguard.scorer.rules;

import com.railguard.scorer.decision.Decision;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import tools.jackson.core.JacksonException;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.dataformat.yaml.YAMLMapper;

/**
 * The rules from rules.v1.yaml, evaluated in file order. Parsed strictly against the plan D4
 * grammar, the same one rg_common.rules uses: anything unknown or missing fails at startup.
 */
public final class RuleSet {

  private static final YAMLMapper YAML =
      YAMLMapper.builder().enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build();
  private static final Set<String> FILE_KEYS = Set.of("version", "rules");
  private static final Set<String> RULE_KEYS = Set.of("id", "role", "outcome", "code", "when");

  private final List<Rule> rules;

  private RuleSet(List<Rule> rules) {
    this.rules = List.copyOf(rules);
  }

  /** Parses a rules file; throws IllegalArgumentException if it is malformed or incomplete. */
  public static RuleSet load(InputStream yaml) {
    JsonNode root;
    try {
      root = YAML.readTree(yaml);
    } catch (JacksonException e) {
      throw new IllegalArgumentException("invalid rules file: " + e.getOriginalMessage(), e);
    }
    requireKeys(root, FILE_KEYS, "a rules file");
    if (!root.get("rules").isArray()) {
      throw new IllegalArgumentException("rules must be a list");
    }
    Set<String> inputs = new HashSet<>(featureNames());
    inputs.addAll(List.of("amount_cents", "mode", Condition.SHARE));
    List<Rule> rules = new ArrayList<>();
    for (JsonNode rule : root.get("rules").values()) {
      rules.add(rule(rule, inputs));
    }
    return new RuleSet(rules);
  }

  /** The rules that fire for these inputs, in file order. */
  public List<Rule> evaluate(RuleInputs in) {
    return rules.stream().filter(r -> r.matches(in)).toList();
  }

  private static Rule rule(JsonNode raw, Set<String> inputs) {
    requireKeys(raw, RULE_KEYS, "a rule");
    String id = text(raw, "id");
    JsonNode when = raw.get("when");
    if (!when.isArray() || when.isEmpty()) {
      throw new IllegalArgumentException("rule " + id + " needs at least one condition");
    }
    List<Condition> conditions = new ArrayList<>();
    for (JsonNode c : when.values()) {
      conditions.add(condition(c, inputs));
    }
    return new Rule(
        id,
        named(Rule.Role.class, text(raw, "role")),
        named(Decision.Outcome.class, text(raw, "outcome").toLowerCase(Locale.ROOT)),
        text(raw, "code"),
        conditions);
  }

  private static Condition condition(JsonNode raw, Set<String> inputs) {
    if (!raw.isObject() || !raw.has("input") || raw.size() != 2) {
      throw new IllegalArgumentException("a condition is an input and one comparator: " + raw);
    }
    String input = text(raw, "input");
    if (!inputs.contains(input)) {
      throw new IllegalArgumentException("unknown rule input " + input);
    }
    String opKey = raw.propertyNames().stream().filter(k -> !k.equals("input")).findFirst().get();
    Condition.Op op = named(Condition.Op.class, opKey);
    JsonNode value = raw.get(opKey);
    if (input.equals("mode")) {
      if (op != Condition.Op.EQ || !value.isString()) {
        throw new IllegalArgumentException("mode only takes eq MODEL or RULES_ONLY: " + raw);
      }
      return new Condition.ModeIs(
          named(Decision.Mode.class, value.asString().toLowerCase(Locale.ROOT)));
    }
    if (!value.isNumber()) {
      throw new IllegalArgumentException(input + " needs a number: " + raw);
    }
    return new Condition.Compare(input, op, value.doubleValue());
  }

  /** The enum constant whose lower-case name is exactly {@code key}. */
  private static <E extends Enum<E>> E named(Class<E> type, String key) {
    for (E e : type.getEnumConstants()) {
      if (e.name().toLowerCase(Locale.ROOT).equals(key)) {
        return e;
      }
    }
    throw new IllegalArgumentException("unknown " + type.getSimpleName() + " " + key);
  }

  private static void requireKeys(JsonNode node, Set<String> keys, String what) {
    if (!node.isObject() || !new HashSet<>(node.propertyNames()).equals(keys)) {
      throw new IllegalArgumentException(what + " has exactly the keys " + keys + ": " + node);
    }
  }

  private static String text(JsonNode node, String key) {
    if (!node.get(key).isString()) {
      throw new IllegalArgumentException(key + " must be text: " + node);
    }
    return node.get(key).asString();
  }

  private static Set<String> featureNames() {
    try (InputStream in =
        RuleSet.class.getResourceAsStream("/contracts/features/features.v1.yaml")) {
      if (in == null) {
        throw new IllegalStateException("features.v1.yaml is missing from the classpath");
      }
      Set<String> names = new HashSet<>();
      for (JsonNode f : YAML.readTree(in).get("features").values()) {
        names.add(f.get("name").asString());
      }
      return names;
    } catch (IOException e) {
      throw new UncheckedIOException(e);
    }
  }
}
