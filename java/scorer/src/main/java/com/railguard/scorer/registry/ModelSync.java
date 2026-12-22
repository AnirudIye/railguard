package com.railguard.scorer.registry;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelHolder;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Keeps the champion and shadow slots matching registry-api (spec 4.3 step 5, 9.4; plan D4): on
 * startup, on each lifecycle event and every scorer.model.retry. A registry that can't answer
 * changes nothing; a refused champion leaves the current one serving; a refused shadow leaves its
 * slot empty, because the inventory has ended the one before it; no champion means rules only.
 */
public final class ModelSync implements AutoCloseable {

  private static final Logger LOG = LoggerFactory.getLogger(ModelSync.class);

  private final RegistryClient registry;
  private final ArtifactVerifier verifier;
  private final ModelHolder holder;
  private final ScorerProperties.Model config;
  private volatile boolean started;
  private final ScheduledExecutorService timer =
      Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "model-sync");
        t.setDaemon(true);
        return t;
      });

  public ModelSync(
      RegistryClient registry,
      ArtifactVerifier verifier,
      ModelHolder holder,
      ScorerProperties.Model config) {
    this.registry = registry;
    this.verifier = verifier;
    this.holder = holder;
    this.config = config;
  }

  /**
   * The first sync, retried with a doubling backoff while registry-api can't answer, then one every
   * scorer.model.retry. With no champion after it, rules only, or with require-model a refusal to
   * start.
   */
  public void start() throws InterruptedException {
    Duration backoff = config.startupBackoff();
    for (int attempt = 1; ; attempt++) {
      try {
        synchronized (this) {
          sync();
        }
        break;
      } catch (RegistryUnavailableException e) {
        if (attempt >= config.startupAttempts()) {
          LOG.warn("registry-api unavailable after {} attempts: {}", attempt, e.getMessage());
          break;
        }
        LOG.warn(
            "registry-api unavailable (attempt {} of {}), retrying in {}: {}",
            attempt,
            config.startupAttempts(),
            backoff,
            e.getMessage());
        Thread.sleep(backoff.toMillis());
        backoff = backoff.multipliedBy(2);
      } catch (RuntimeException e) {
        LOG.error("model sync failed at startup", e); // decided below, as for no answer
        break;
      }
    }
    if (holder.champion().isEmpty()) {
      if (config.requireModel()) {
        throw new IllegalStateException("scorer.model.require-model is set and no champion loaded");
      }
      LOG.warn("no champion: deciding by rules only, syncing again every {}", config.retry());
    }
    long every = config.retry().toMillis();
    var unused = timer.scheduleWithFixedDelay(this::syncNow, every, every, TimeUnit.MILLISECONDS);
    started = true;
  }

  /** True once {@link #start()} has returned: a champion is loaded or rules only is settled. */
  public boolean started() {
    return started;
  }

  /** One sync, logging instead of throwing: callers are the timer and the lifecycle listener. */
  public synchronized void syncNow() {
    try {
      sync();
    } catch (RegistryUnavailableException e) {
      LOG.warn("registry-api unavailable, keeping the current models: {}", e.getMessage());
    } catch (RuntimeException e) {
      // A throw would end the scheduled syncs for good.
      LOG.error("model sync failed, keeping the current models", e);
    }
  }

  private void sync() throws RegistryUnavailableException {
    Optional<Deployment> wantChampion = registry.champion();
    Optional<Deployment> wantShadow = registry.shadow();
    LoadedModel champion = holder.champion().orElse(null);
    LoadedModel shadow = holder.shadow().orElse(null);
    List<LoadedModel> held = new ArrayList<>();
    holder.champion().ifPresent(held::add);
    holder.shadow().ifPresent(held::add);
    Set<Deployment> refused = new HashSet<>();
    LoadedModel nextChampion;
    LoadedModel nextShadow;
    try {
      nextChampion = target(wantChampion, champion, held, refused);
      nextShadow = target(wantShadow, null, held, refused);
    } catch (RegistryUnavailableException | RuntimeException e) {
      held.stream().filter(m -> m != champion && m != shadow).forEach(LoadedModel::close);
      throw e;
    }
    if (nextChampion != champion) {
      holder.swapChampion(nextChampion);
      if (nextChampion == null) {
        LOG.warn("no champion: deciding by rules only");
      } else {
        LOG.info("champion is now {}", describe(nextChampion));
      }
    }
    if (nextShadow != shadow) {
      holder.setShadow(nextShadow);
      LOG.info("shadow is now {}", nextShadow == null ? "none" : describe(nextShadow));
    }
  }

  /**
   * The model a slot should hold (null for none): one already held if it is the version wanted, so
   * a promoted shadow is never loaded twice, else a verified download added to {@code held}. A
   * refusal gives {@code ifRefused} and isn't retried for the other slot in this sync.
   */
  private LoadedModel target(
      Optional<Deployment> wanted,
      LoadedModel ifRefused,
      List<LoadedModel> held,
      Set<Deployment> refused)
      throws RegistryUnavailableException {
    if (wanted.isEmpty()) {
      return null;
    }
    Deployment d = wanted.get();
    for (LoadedModel m : held) {
      if (m.meta().version() == d.version() && m.meta().onnxSha256().equals(d.artifactSha256())) {
        return m;
      }
    }
    if (refused.contains(d)) {
      return ifRefused;
    }
    try {
      LoadedModel loaded =
          verifier.verify(d, registry.meta(d.version()), registry.artifact(d.version()));
      held.add(loaded);
      return loaded;
    } catch (ModelRefusedException e) {
      refused.add(d); // the verifier has logged and counted it
      return ifRefused;
    }
  }

  private static String describe(LoadedModel m) {
    return m.meta().modelName() + " v" + m.meta().version();
  }

  @Override
  public void close() {
    timer.shutdownNow();
  }
}
