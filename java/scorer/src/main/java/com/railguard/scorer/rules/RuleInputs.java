package com.railguard.scorer.rules;

import com.railguard.scorer.decision.Decision;
import java.util.Map;

/**
 * What a rule can look at: the amount, the scorer's mode and the feature vector by name. Features
 * are null until the topology computes them (M4); rules that need them then don't fire.
 */
public record RuleInputs(long amountCents, Decision.Mode mode, Map<String, Double> features) {}
