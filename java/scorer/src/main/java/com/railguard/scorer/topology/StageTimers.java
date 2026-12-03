package com.railguard.scorer.topology;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;

/** The scorer's stage timers (spec 9.7): parse, dedupe, hop1, hop2, score, rules and emit. */
public final class StageTimers {

  private StageTimers() {}

  public static Timer timer(MeterRegistry meters, String stage) {
    return Timer.builder("railguard_stage")
        .description("Time spent in one scorer stage per payment")
        .tag("stage", stage)
        .publishPercentileHistogram()
        .register(meters);
  }
}
