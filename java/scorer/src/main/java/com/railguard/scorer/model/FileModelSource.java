package com.railguard.scorer.model;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.FeatureSpec;
import java.nio.file.Path;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * STUB until M6's registry (PROGRESS "Stubs in place"): loads the champion, and optionally a
 * shadow, from local folders (scorer.model.dir, scorer.model.shadow-dir). With no folder the scorer
 * stays rules-only. If the folder can't be served, it retries every scorer.model.retry, unless
 * scorer.model.require-model is set, in which case startup fails.
 */
public final class FileModelSource implements AutoCloseable {

  private static final Logger LOG = LoggerFactory.getLogger(FileModelSource.class);

  private final ModelHolder holder;
  private final ScorerProperties.Model config;
  private final FeatureSpec spec;
  private final ScheduledExecutorService retry =
      Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "model-retry");
        t.setDaemon(true);
        return t;
      });

  public FileModelSource(ModelHolder holder, ScorerProperties.Model config, FeatureSpec spec) {
    this.holder = holder;
    this.config = config;
    this.spec = spec;
  }

  public void start() {
    if (config.dir() == null || config.dir().isBlank()) {
      if (config.requireModel()) {
        throw new IllegalStateException("scorer.model.require-model is set but no model folder is");
      }
      LOG.info("no model folder configured: deciding by rules only");
      return;
    }
    if (!tryLoad() && config.requireModel()) {
      throw new IllegalStateException(
          "scorer.model.require-model is set and " + config.dir() + " can't be served");
    }
    if (holder.champion().isEmpty()) {
      long every = config.retry().toMillis();
      var unused =
          retry.scheduleWithFixedDelay(
              () -> {
                if (holder.champion().isEmpty() && tryLoad()) {
                  retry.shutdown();
                }
              },
              every,
              every,
              TimeUnit.MILLISECONDS);
    }
    if (config.shadowDir() != null && !config.shadowDir().isBlank()) {
      try {
        holder.setShadow(LoadedModel.load(Path.of(config.shadowDir()), spec));
      } catch (ModelLoadException e) {
        LOG.warn("shadow model not loaded: {}", e.getMessage());
      }
    }
  }

  private boolean tryLoad() {
    try {
      LoadedModel model = LoadedModel.load(Path.of(config.dir()), spec);
      holder.swapChampion(model);
      LOG.info("serving model {} v{}", model.meta().modelName(), model.meta().version());
      return true;
    } catch (ModelLoadException e) {
      LOG.warn("model not loaded, deciding by rules only: {}", e.getMessage());
      return false;
    }
  }

  @Override
  public void close() {
    retry.shutdownNow();
  }
}
