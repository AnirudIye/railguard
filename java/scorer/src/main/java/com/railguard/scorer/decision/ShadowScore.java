package com.railguard.scorer.decision;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/**
 * A shadow model's score for one payment: contract shadow_score.v1 (spec 6.2). It sits beside the
 * champion's decision and never changes it. championVersion is null when no champion was loaded.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record ShadowScore(
    String uetr,
    String eventTime,
    String modelName,
    int modelVersion,
    double score,
    Decision.Outcome wouldDecide,
    Integer championVersion,
    Decision.Outcome championDecision) {}
