package com.railguard.scorer.config;

import com.railguard.scorer.features.Backlog;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.registry.ArtifactVerifier;
import com.railguard.scorer.registry.LifecycleListener;
import com.railguard.scorer.registry.ModelSync;
import com.railguard.scorer.registry.RegistryClient;
import com.railguard.scorer.rules.RuleSet;
import com.railguard.scorer.topology.ScorerTopology;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.net.URI;
import org.apache.kafka.streams.Topology;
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

  /** The champion and shadow come from registry-api, through the scorer's gate (spec 4.3). */
  @Bean(initMethod = "start", destroyMethod = "close")
  ModelSync modelSync(ScorerProperties props, ModelHolder holder, MeterRegistry meters) {
    ScorerProperties.Registry registry = props.registry();
    return new ModelSync(
        new RegistryClient(URI.create(registry.url()), registry.modelName(), registry.timeout()),
        new ArtifactVerifier(FeatureSpec.load(), meters),
        holder,
        props.model());
  }

  /** Off with the streams: both need Kafka, which the web-only test doesn't have. */
  @Bean(initMethod = "start", destroyMethod = "close")
  @ConditionalOnProperty(
      name = "scorer.streams.enabled",
      havingValue = "true",
      matchIfMissing = true)
  LifecycleListener lifecycleListener(ScorerProperties props, ModelSync sync) {
    return new LifecycleListener(
        props.kafka().bootstrapServers(),
        props.topics().lifecycle(),
        props.registry().modelName(),
        sync::syncNow);
  }

  @Bean(destroyMethod = "close")
  @ConditionalOnProperty(
      name = "scorer.streams.enabled",
      havingValue = "true",
      matchIfMissing = true)
  Backlog backlog(ScorerProperties props) {
    return new Backlog(props);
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
      ModelHolder holder,
      Backlog backlog) {
    return new ScorerStreams(
        props, meters, topology(props, ingest, rules, meters, holder, backlog));
  }

  /** The topology as the scorer runs it, for the Kafka tests too. */
  public static Topology topology(
      ScorerProperties props,
      IngestService ingest,
      RuleSet rules,
      MeterRegistry meters,
      ModelHolder holder,
      Backlog backlog) {
    return ScorerTopology.build(
        props, ingest, rules, System::currentTimeMillis, meters, holder, backlog::readUntil);
  }
}
