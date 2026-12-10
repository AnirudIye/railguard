package com.railguard.scorer.config;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;
import org.apache.kafka.streams.state.internals.BlockBasedTableConfigWithAccessibleCache;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.rocksdb.BlockBasedTableConfig;
import org.rocksdb.FlushOptions;
import org.rocksdb.Options;
import org.rocksdb.RocksDB;

class BoundedRocksDbConfigTest {

  private static BlockBasedTableConfigWithAccessibleCache tableOf(Options options) {
    return (BlockBasedTableConfigWithAccessibleCache) options.tableFormatConfig();
  }

  @Test
  void everyStoreSharesOneBlockCacheAndOneWriteBufferManager(@TempDir Path dir) throws Exception {
    BoundedRocksDbConfig setter = new BoundedRocksDbConfig();
    try (Options a = new Options();
        Options b = new Options()) {
      a.setCreateIfMissing(true);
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

      // The native table factory must hold the shared cache too, not only the Java config object:
      // after a flush, reading the data back must put blocks into the shared cache.
      try (RocksDB db = RocksDB.open(a, dir.resolve("db").toString());
          FlushOptions flush = new FlushOptions().setWaitForFlush(true)) {
        for (int i = 0; i < 2_000; i++) {
          db.put(("key" + i).getBytes(UTF_8), new byte[200]);
        }
        db.flush(flush);
        long afterFlush = tableOf(a).blockCache().getUsage();
        for (int i = 0; i < 2_000; i++) {
          db.get(("key" + i).getBytes(UTF_8));
        }
        assertThat(tableOf(a).blockCache().getUsage()).isGreaterThan(afterFlush);
      }

      // Closing one store must leave the shared objects usable for the others.
      setter.close("store-a", a);
      assertThat(tableOf(b).blockCache().getUsage()).isGreaterThanOrEqualTo(0);
    }
  }
}
