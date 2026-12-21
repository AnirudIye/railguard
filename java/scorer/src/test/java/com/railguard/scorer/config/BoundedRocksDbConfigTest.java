package com.railguard.scorer.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;
import java.util.Map;
import org.apache.kafka.streams.state.internals.BlockBasedTableConfigWithAccessibleCache;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.rocksdb.BlockBasedTableConfig;
import org.rocksdb.Options;
import org.rocksdb.RocksDB;

class BoundedRocksDbConfigTest {

  private static final String CACHE_STATS = "rocksdb.block-cache-entry-stats";

  private static BlockBasedTableConfigWithAccessibleCache tableOf(Options options) {
    return (BlockBasedTableConfigWithAccessibleCache) options.tableFormatConfig();
  }

  @Test
  void everyStoreSharesOneBlockCacheAndOneWriteBufferManager(@TempDir Path dir) throws Exception {
    BoundedRocksDbConfig setter = new BoundedRocksDbConfig();
    try (Options a = new Options();
        Options b = new Options()) {
      // Kafka hands the setter its own table config subclass, which exposes the cache.
      a.setTableFormatConfig(new BlockBasedTableConfigWithAccessibleCache());
      b.setTableFormatConfig(new BlockBasedTableConfigWithAccessibleCache());
      setter.setConfig("store-a", a, Map.of());
      setter.setConfig("store-b", b, Map.of());

      assertThat(tableOf(a).blockCache()).isNotNull().isSameAs(tableOf(b).blockCache());
      assertThat(tableOf(a).blockCache().getUsage()).isGreaterThanOrEqualTo(0);
      assertThat(a.writeBufferManager()).isNotNull().isSameAs(b.writeBufferManager());
      assertThat(((BlockBasedTableConfig) a.tableFormatConfig()).cacheIndexAndFilterBlocks())
          .isTrue();

      // The native table factories must hold the shared cache too, not only the Java config
      // objects: both stores' RocksDB report one block cache, at the shared capacity, and a store
      // without the setter reports another. (Cache usage can't show this: the flush thread frees
      // the memtable's write-buffer reservation in the same cache after flush() returns, so usage
      // can fall while blocks load.)
      a.setCreateIfMissing(true);
      b.setCreateIfMissing(true);
      try (Options plain = new Options().setCreateIfMissing(true);
          RocksDB dbA = RocksDB.open(a, dir.resolve("a").toString());
          RocksDB dbB = RocksDB.open(b, dir.resolve("b").toString());
          RocksDB dbPlain = RocksDB.open(plain, dir.resolve("plain").toString())) {
        Map<String, String> statsA = dbA.getMapProperty(CACHE_STATS);
        assertThat(statsA.get("id"))
            .isNotBlank()
            .isEqualTo(dbB.getMapProperty(CACHE_STATS).get("id"));
        assertThat(statsA.get("capacity")).isEqualTo(String.valueOf(512L * 1024 * 1024));
        assertThat(dbPlain.getMapProperty(CACHE_STATS).get("id")).isNotEqualTo(statsA.get("id"));
      }

      // Closing one store must leave the shared objects usable for the others.
      setter.close("store-a", a);
      assertThat(tableOf(b).blockCache().getUsage()).isGreaterThanOrEqualTo(0);
    }
  }
}
