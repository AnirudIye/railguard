package com.railguard.scorer.config;

import static org.assertj.core.api.Assertions.assertThat;

import org.apache.kafka.streams.state.internals.BlockBasedTableConfigWithAccessibleCache;
import org.junit.jupiter.api.Test;
import org.rocksdb.BlockBasedTableConfig;
import org.rocksdb.Options;

class BoundedRocksDbConfigTest {

  private static BlockBasedTableConfigWithAccessibleCache tableOf(Options options) {
    return (BlockBasedTableConfigWithAccessibleCache) options.tableFormatConfig();
  }

  @Test
  void everyStoreSharesOneBlockCacheAndOneWriteBufferManager() {
    BoundedRocksDbConfig setter = new BoundedRocksDbConfig();
    try (Options a = new Options();
        Options b = new Options()) {
      // Kafka hands the setter its own table config subclass, which exposes the cache.
      a.setTableFormatConfig(new BlockBasedTableConfigWithAccessibleCache());
      b.setTableFormatConfig(new BlockBasedTableConfigWithAccessibleCache());
      setter.setConfig("store-a", a, java.util.Map.of());
      setter.setConfig("store-b", b, java.util.Map.of());

      assertThat(tableOf(a).blockCache()).isNotNull().isSameAs(tableOf(b).blockCache());
      assertThat(tableOf(a).blockCache().getUsage()).isGreaterThanOrEqualTo(0);
      assertThat(a.writeBufferManager()).isNotNull().isSameAs(b.writeBufferManager());
      assertThat(((BlockBasedTableConfig) a.tableFormatConfig()).cacheIndexAndFilterBlocks())
          .isTrue();

      // Closing one store must leave the shared objects usable for the others.
      setter.close("store-a", a);
      assertThat(tableOf(b).blockCache().getUsage()).isGreaterThanOrEqualTo(0);
    }
  }
}
