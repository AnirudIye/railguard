package com.railguard.scorer.config;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.FileModelSource;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.rules.RuleSet;
import com.railguard.scorer.topology.ScorerTopology;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** Wires the ingest, rules and streams beans from the contracts shipped in the jar. */
@Configuration
@EnableConfigurationProperties(ScorerProperties.class)
public class ScorerConfig {

  @Bean
  IngestService ingestService() {
    return IngestService.fromClasspath();
  }

  @Bean
  RuleSet ruleSet() {
    try (InputStream yaml = getClass().getResourceAsStream("/contracts/rules/rules.v1.yaml")) {
      if (yaml == null) {
        throw new IllegalStateException("rules.v1.yaml is missing from the classpath");
      }
      return RuleSet.load(yaml);
    } catch (IOException e) {
      throw new UncheckedIOException(e);
    }
  }

  @Bean(destroyMethod = "close")
  ModelHolder modelHolder(ScorerProperties props, MeterRegistry meters) {
    return new ModelHolder(meters, props.model().drain());
  }

  /** STUB until M6: the model comes from a local folder (spec 9.4). */
  @Bean(initMethod = "start", destroyMethod = "close")
  FileModelSource fileModelSource(ScorerProperties props, ModelHolder holder) {
    return new FileModelSource(holder, props.model(), FeatureSpec.load());
  }

  @Bean
  @ConditionalOnProperty(
      name = "scorer.streams.enabled",
      havingValue = "true",
      matchIfMissing = true)
  ScorerStreams scorerStreams(
      ScorerProperties props,
      IngestService ingest,
      RuleSet rules,
      MeterRegistry meters,
      ModelHolder holder) {
    return new ScorerStreams(
        props,
        ScorerTopology.build(props, ingest, rules, System::currentTimeMillis, meters, holder));
  }
}
