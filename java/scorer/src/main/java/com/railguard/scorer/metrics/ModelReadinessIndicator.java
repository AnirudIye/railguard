package com.railguard.scorer.metrics;

import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.registry.ModelSync;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.stereotype.Component;

/**
 * The readiness member (contributor modelReadiness): UP once the first model sync has settled on a
 * champion or on rules only (spec 12.5), with the model in use as the detail.
 */
@Component("modelReadiness")
public class ModelReadinessIndicator implements HealthIndicator {

  private final ModelSync sync;
  private final ModelHolder holder;

  public ModelReadinessIndicator(ModelSync sync, ModelHolder holder) {
    this.sync = sync;
    this.holder = holder;
  }

  @Override
  public Health health() {
    if (!sync.started()) {
      return Health.down().withDetail("model", "pending").build();
    }
    String model =
        holder
            .champion()
            .map(m -> m.meta().modelName() + " v" + m.meta().version())
            .orElse("rules-only");
    return Health.up().withDetail("model", model).build();
  }
}
