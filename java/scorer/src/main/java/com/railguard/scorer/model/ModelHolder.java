package com.railguard.scorer.model;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The champion and shadow slots (spec 9.4). A swap takes effect at once; the replaced model's
 * session closes after the drain, so in-flight calls finish, and never while either slot still
 * holds it. With no champion the scorer decides by rules alone, and railguard_rules_only reads 1.
 */
public final class ModelHolder implements AutoCloseable {

  private final AtomicReference<LoadedModel> champion = new AtomicReference<>();
  private final AtomicReference<LoadedModel> shadow = new AtomicReference<>();
  private final Duration drain;
  private final ScheduledExecutorService closer =
      Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "model-drain");
        t.setDaemon(true);
        return t;
      });

  public ModelHolder(MeterRegistry meters, Duration drain) {
    this.drain = drain;
    Gauge.builder("railguard_rules_only", this, h -> h.champion().isEmpty() ? 1 : 0)
        .description("1 while no champion model is loaded and decisions are rules only")
        .register(meters);
  }

  public Optional<LoadedModel> champion() {
    return Optional.ofNullable(champion.get());
  }

  public Optional<LoadedModel> shadow() {
    return Optional.ofNullable(shadow.get());
  }

  public void swapChampion(LoadedModel next) {
    retire(champion.getAndSet(next));
  }

  public void setShadow(LoadedModel next) {
    retire(shadow.getAndSet(next));
  }

  private void retire(LoadedModel old) {
    if (old != null) {
      var unused =
          closer.schedule(
              () -> {
                if (old != champion.get() && old != shadow.get()) {
                  old.close();
                }
              },
              drain.toMillis(),
              TimeUnit.MILLISECONDS);
    }
  }

  @Override
  public void close() {
    closer.shutdownNow();
  }
}
