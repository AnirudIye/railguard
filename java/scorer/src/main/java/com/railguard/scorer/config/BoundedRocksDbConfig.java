package com.railguard.scorer.config;

import java.util.Map;
import org.apache.kafka.streams.state.RocksDBConfigSetter;
import org.rocksdb.BlockBasedTableConfig;
import org.rocksdb.LRUCache;
import org.rocksdb.Options;
import org.rocksdb.RocksDB;
import org.rocksdb.WriteBufferManager;

/**
 * Caps the off-heap memory of the RocksDB stores in the process (Kafka Streams' documented
 * pattern). Budget: heap max ~512 MiB + 512 MiB RocksDB + ~140 nonheap + ~30 direct + ~150 native ≈
 * 1.31 GiB of the 2 GiB container limit. The limits are soft: the cache is not a strict capacity
 * limit and the write buffer manager does not stall writes, so use can pass them briefly.
 */
public final class BoundedRocksDbConfig implements RocksDBConfigSetter {

  private static final long CACHE_BYTES = 512L * 1024 * 1024;
  private static final long WRITE_BUFFER_BYTES = 256L * 1024 * 1024;

  // Shared by all stores; never closed, they live as long as the process.
  private static final LRUCache CACHE;
  private static final WriteBufferManager WRITE_BUFFERS;

  static {
    RocksDB.loadLibrary(); // the setter class can load before any store has
    CACHE = new LRUCache(CACHE_BYTES, -1, false, 0.1);
    WRITE_BUFFERS = new WriteBufferManager(WRITE_BUFFER_BYTES, CACHE);
  }

  @Override
  public void setConfig(String storeName, Options options, Map<String, Object> configs) {
    BlockBasedTableConfig tableConfig = (BlockBasedTableConfig) options.tableFormatConfig();
    tableConfig.setBlockCache(CACHE);
    tableConfig.setCacheIndexAndFilterBlocks(true);
    tableConfig.setCacheIndexAndFilterBlocksWithHighPriority(true);
    tableConfig.setPinTopLevelIndexAndFilter(true);
    options.setWriteBufferManager(WRITE_BUFFERS);
    options.setTableFormatConfig(tableConfig);
  }

  @Override
  public void close(String storeName, Options options) {
    // Deliberately empty: the cache and write buffer manager are shared by every store.
  }
}
