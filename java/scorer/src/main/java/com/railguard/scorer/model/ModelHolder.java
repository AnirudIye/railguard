package com.railguard.scorer.model;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The champion and shadow slots (spec 9.4). A swap takes effect at once; the replaced model's
 * session closes once it has been out of both slots for a full drain since it last left one, so
 * in-flight calls finish. With no champion the scorer decides by rules alone, and
 * railguard_rules_only reads 1.
 */
public final class ModelHolder implements AutoCloseable {

  private final AtomicReference<LoadedModel> champion = new AtomicReference<>();
  private final AtomicReference<LoadedModel> shadow = new AtomicReference<>();
  private final Duration drain;
  private final Map<LoadedModel, Long> leftAt = new HashMap<>(); // nanoTime, guarded by this
  private final ScheduledExecutorService closer =
      new ScheduledThreadPoolExecutor(
          1,
          r -> {
            Thread t = new Thread(r, "model-drain");
            t.setDaemon(true);
            return t;
          },
          new ThreadPoolExecutor.DiscardPolicy()); // after close(), nothing is left to drain

  public ModelHolder(MeterRegistry meters, Duration drain) {
    this.drain = drain;
    Gauge.builder("railguard_rules_only", this, h -> h.champion().isEmpty() ? 1 : 0)
        .description("1 while no champion model is loaded and decisions are rules only")
        .register(meters);
    registerVersion(meters, "champion", champion);
    registerVersion(meters, "shadow", shadow);
  }

  private static void registerVersion(
      MeterRegistry meters, String slot, AtomicReference<LoadedModel> ref) {
    Gauge.builder(
            "railguard_model_version", ref, r -> r.get() == null ? 0 : r.get().meta().version())
        .description("Version of the model in the slot; 0 when it is empty")
        .tag("slot", slot)
        .register(meters);
  }

  public Optional<LoadedModel> champion() {
    return Optional.ofNullable(champion.get());
  }

  public Optional<LoadedModel> shadow() {
    return Optional.ofNullable(shadow.get());
  }

  // Writers and the close check share a lock, so a check sees a slot and its leftAt entry change
  // together. A model moving between slots is safe because it drains from the last one it left.
  public synchronized void swapChampion(LoadedModel next) {
    retire(champion.getAndSet(next));
  }

  public synchronized void setShadow(LoadedModel next) {
    retire(shadow.getAndSet(next));
  }

  private void retire(LoadedModel old) {
    if (old != null) {
      leftAt.put(old, System.nanoTime());
      var unused =
          closer.schedule(() -> closeIfDrained(old), drain.toNanos(), TimeUnit.NANOSECONDS);
    }
  }

  /** Each removal schedules one check; only the one a full drain after the latest acts. */
  private synchronized void closeIfDrained(LoadedModel old) {
    Long left = leftAt.get(old);
    if (left == null || System.nanoTime() - left < drain.toNanos()) {
      return; // already handled, or it left a slot again since and that check decides
    }
    leftAt.remove(old);
    if (old != champion.get() && old != shadow.get()) {
      old.close();
    }
  }

  @Override
  public void close() {
    closer.shutdownNow();
  }
}
