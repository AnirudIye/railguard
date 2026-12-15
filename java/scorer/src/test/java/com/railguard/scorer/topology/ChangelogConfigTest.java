package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;

import org.apache.kafka.common.serialization.Serdes;
import org.junit.jupiter.api.Test;

class ChangelogConfigTest {

  @Test
  void persistentStoresLogToChangelogsTheCleanerCanCompact() {
    var store = ScorerTopology.persistentStore("x", Serdes.String(), Serdes.Long());

    assertThat(store.loggingEnabled()).isTrue();
    assertThat(store.logConfig())
        .containsEntry("segment.bytes", "67108864")
        .containsEntry("delete.retention.ms", "3600000");
  }
}
