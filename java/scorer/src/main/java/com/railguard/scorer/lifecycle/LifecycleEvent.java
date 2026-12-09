package com.railguard.scorer.lifecycle;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/**
 * A model lifecycle change from registry-api on models.lifecycle.v1: contract lifecycle_event.v1
 * (spec 6.2). action is PROMOTED_SHADOW, PROMOTED_CHAMPION, RETIRED or SHADOW_ENDED.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record LifecycleEvent(
    String eventId,
    String modelName,
    int modelVersion,
    String action,
    String artifactSha256,
    String atWall,
    String actor) {}
